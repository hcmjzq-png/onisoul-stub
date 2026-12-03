"""Reward parcels, trusted issuance receipts and exactly-once credit.

Wire evidence: InboxReader, InboxResolveWorker, PluginRunner_DoReceiveMail and
RewardProcessor from the original client. socialInbox is our private versioned
storage contract, NOT an original mail format. Issuance is server-internal only.
Rewards and permanent consumed-ID tombstones share the existing player save.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from functools import partial
from typing import Any

from app.business.card_issuance import CARD_ISSUANCE, GENERIC_ISSUANCE, CardChannel, CardIssuance
from app.business.player_services import PlayerServices, integer
from app.business.production_inventory import RESOURCES
from app.business.reward_delivery import RewardDelivery


class SocialInboxServices(PlayerServices):
    RESOURCES = RESOURCES
    # Support the bundled plugin's 0..499 request; not an original server limit.
    BATCH_LIMIT = 500

    def stage_parcel(self, player: dict, *, issuance_id: str, source: dict,
                     rewards: dict, created_time: float,
                     card_issuance: CardIssuance = GENERIC_ISSUANCE) -> str:
        """Trusted gameplay/admin only, inside the caller's player transaction.

        Never register this as an RPC or pass request params here. The caller
        authenticates its authority and binds issuance_id to a real event. This
        API stages the parcel AND durable provenance; it does not save/commit.
        No original expiry is known, so this explicit subset has no expiry.
        """
        ledger = copy.deepcopy(self.ledger(player))
        if (not isinstance(issuance_id, str) or not issuance_id.strip()
                or issuance_id.strip() != issuance_id or len(issuance_id) > 200):
            raise ValueError("stable server issuance_id required")
        if (not isinstance(source, dict) or set(source) != {"kind", "authority", "reference"}
                or source["kind"] not in ("administrator", "gameplay")
                or any(not isinstance(source[k], str) or not source[k].strip()
                       or len(source[k]) > 500 for k in ("authority", "reference"))):
            raise ValueError("trusted issuer provenance required")
        if card_issuance.channel == CardChannel.MATERIAL_REVIEW and source["kind"] != "administrator":
            raise ValueError("material review requires an administrator")
        parcel = self.parcel({"createdTime": created_time, "rewards": rewards,
                              CARD_ISSUANCE: card_issuance.record()})
        if any(item.startswith("item01_") for item in parcel["rewards"]):
            parcel[CARD_ISSUANCE] = card_issuance.record()
        pid = player["entity"].get("playerId")
        if not isinstance(pid, str) or not pid:
            raise ValueError("persisted recipient ID required")
        digest = hashlib.sha256(json.dumps([pid, issuance_id],
            ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()
        parcel_id = "social-" + digest
        issuance = copy.deepcopy(player.get("socialInboxIssuances", {"version": 1, "grants": {}}))
        if (not isinstance(issuance, dict) or set(issuance) != {"version", "grants"}
                or type(issuance["version"]) is not int or issuance["version"] != 1
                or not isinstance(issuance["grants"], dict)):
            raise ValueError("no stub response: issuance ledger migration required")
        receipt = {"parcelId": parcel_id, "source": copy.deepcopy(source), **parcel}
        previous = issuance["grants"].get(issuance_id)
        if previous is not None:
            if (not isinstance(previous, dict) or previous.keys() - {CARD_ISSUANCE} != receipt.keys() - {CARD_ISSUANCE}
                    or previous["parcelId"] != parcel_id or previous["source"] != source
                    or previous["rewards"] != parcel["rewards"]
                    or CARD_ISSUANCE in previous and previous[CARD_ISSUANCE] != parcel.get(CARD_ISSUANCE)):
                raise ValueError("issuance ID already bound to different contents")
            stored = self.parcel({k: previous[k] for k in ("createdTime", "rewards", CARD_ISSUANCE)
                                  if k in previous})
            if parcel_id in ledger["pending"]:
                pending = ledger["pending"][parcel_id]
                if (self.parcel(pending) != stored
                        or pending.get(CARD_ISSUANCE) != previous.get(CARD_ISSUANCE)):
                    raise ValueError("no stub response: issuance/parcel mismatch requires repair")
            elif parcel_id not in ledger["resolved"]:
                raise ValueError("no stub response: issuance receipt has no parcel or tombstone")
            return parcel_id  # Retry never refreshes time or resurrects a claim.
        if parcel_id in ledger["pending"] or parcel_id in ledger["resolved"]:
            raise ValueError("no stub response: parcel ID collision requires repair")
        ledger["pending"][parcel_id] = parcel
        issuance["grants"][issuance_id] = receipt
        player["socialInbox"] = ledger
        player["socialInboxIssuances"] = issuance
        return parcel_id

    def register(self, registry: Any) -> None:
        for api, action in (("inbox/getParcels", self.parcels),
                            ("inbox/resolveParcels", self.resolve)):
            registry.register(api, self.service._guard(api, partial(self.call, api, action)))

    @staticmethod
    def ledger(player: dict) -> dict:
        if not (player.get("entity") or {}).get("created"):
            raise ValueError("created player required")
        ledger = player.get("socialInbox", {"version": 1, "pending": {}, "resolved": {}})
        if (not isinstance(ledger, dict) or set(ledger) != {"version", "pending", "resolved"}
                or type(ledger["version"]) is not int or ledger["version"] != 1
                or not isinstance(ledger["pending"], dict) or not isinstance(ledger["resolved"], dict)
                or any(not isinstance(k, str) or not k for k in (*ledger["pending"], *ledger["resolved"]))
                or any(v is not True for v in ledger["resolved"].values())
                or ledger["pending"].keys() & ledger["resolved"].keys()):
            raise ValueError("no stub response: inbox migration or reused parcel ID requires repair")
        return ledger

    def potion_items(self) -> dict[str, str]:
        items, potions = self.table("item07"), self.table("potion")
        return {
            code: row["parameterId"]
            for code, row in items.items()
            if row.get("category") == "consumable"
            and row.get("enable") is True
            and potions.get(row.get("parameterId"), {}).get("itemID") == code
        }

    def parcel(self, row: Any) -> dict:
        # Exact private schema prevents unknown expiry/conditions being ignored.
        if not isinstance(row, dict) or row.keys() - {CARD_ISSUANCE} != {"createdTime", "rewards"}:
            raise ValueError("no stub response: unsupported stored parcel schema")
        stamp = row["createdTime"]
        if (type(stamp) not in (int, float) or not math.isfinite(stamp)
                or not 0 <= stamp <= 253402271999):
            raise ValueError("no stub response: invalid parcel timestamp")
        rewards = row["rewards"]
        if not isinstance(rewards, dict) or not rewards:
            raise ValueError("no stub response: materialized parcel rewards required")
        issuance = CardIssuance.from_record(row.get(CARD_ISSUANCE))
        validated = RewardDelivery(self.service, issuance=issuance).validate(rewards)
        return {"createdTime": float(stamp),
                "rewards": {item: float(amount) for item, amount in validated.items()}}

    @staticmethod
    def add_source_names(player: dict, parcels: dict) -> None:
        """Copy a public label from trusted issuance receipts into the response."""
        issuance = player.get("socialInboxIssuances")
        grants = issuance.get("grants") if isinstance(issuance, dict) else None
        if not parcels or not isinstance(grants, dict):
            return
        for receipt in grants.values():
            if not isinstance(receipt, dict):
                continue
            key = receipt.get("parcelId")
            source = receipt.get("source")
            if not isinstance(key, str) or key not in parcels or not isinstance(source, dict):
                continue
            parcel = parcels[key]
            if receipt.get("createdTime") != parcel["createdTime"] or receipt.get("rewards") != parcel["rewards"]:
                continue
            kind = source.get("kind")
            authority = source.get("authority")
            if kind == "administrator":
                portal = isinstance(authority, str) and authority.startswith("local-portal:")
                parcel["name"] = "网页管理后台发放" if portal else "管理员发放"
            elif kind == "gameplay":
                parcel["name"] = "玩法奖励"

    def parcels(self, player: dict, params: dict) -> dict:
        ledger = self.ledger(player)
        start = integer(params.get("start"))
        end = integer(params.get("end"), -1)
        if end != -1 and (end < start or end - start + 1 > self.BATCH_LIMIT):
            raise ValueError("unsupported inbox page range")
        # Inclusive end and deterministic timestamp/ID order are compatibility
        # choices; UI independently sorts by createdTime. No dummy parcels.
        pending = {key: self.parcel(row) for key, row in ledger["pending"].items()}
        ids = sorted(pending, key=lambda key: (-pending[key]["createdTime"], key))
        selected = ids[start:] if end == -1 else ids[start:end + 1]
        parcels = {key: pending[key] for key in selected}
        self.add_source_names(player, parcels)
        return {"parcels": parcels, "totalCount": float(len(ids))}

    def resolve(self, player: dict, params: dict) -> dict:
        """Stage per-parcel grants under the caller's player lock and one CAS.

        RewardDelivery grants on a draft: a failed later item leaves the whole
        parcel pending. Rewards and permanent tombstones commit together via
        PlayerServices.call; direct callers must provide the same transaction.
        """
        ledger = copy.deepcopy(self.ledger(player))
        requests = params.get("responses")
        if (not isinstance(requests, dict) or len(requests) > self.BATCH_LIMIT
                or any(not isinstance(key, str) or not key for key in requests)):
            raise ValueError("responses must be a parcel-ID map of at most 500 entries")
        successful, failed = {}, {}
        for parcel_id, decision in requests.items():
            try:
                if decision != "accept":
                    raise ValueError("no stub response: only accept is supported")
                if parcel_id in ledger["resolved"]:
                    # Replaying reward deltas would double the client's display.
                    # Lost-response callers must reconcile their resource snapshot.
                    successful[parcel_id] = {"rewards": {}}
                    continue
                if parcel_id not in ledger["pending"]:
                    raise ValueError("unknown parcel for this player")
                pending = ledger["pending"][parcel_id]
                row = self.parcel(pending)
                issuance = CardIssuance.from_record(pending.get(CARD_ISSUANCE))
                # Inventory validates the whole reward before updating any balance.
                RewardDelivery(self.service, issuance=issuance).grant(player, row["rewards"])
                del ledger["pending"][parcel_id]
                ledger["resolved"][parcel_id] = True
                successful[parcel_id] = {"rewards": row["rewards"]}
            except ValueError as exc:
                # The original consumer uses failed.Count, not the value schema.
                # These diagnostic strings are a simulator compatibility choice.
                failed[parcel_id] = str(exc)
        if ledger != self.ledger(player):
            player["socialInbox"] = ledger
        # Compatible PC synchronizes this AFTER applying native reward deltas,
        # including a lost-response retry whose rewards map is deliberately empty.
        snapshot = {"resources": copy.deepcopy(player["resources"]),
                    # Direct transactional callers may hold pre-action-point saves.
                    # An empty map leaves the PC's points unchanged; never invent
                    # balances or mutate the save while projecting this snapshot.
                    "actionPoints": copy.deepcopy(player.get("actionPoints") or {}),
                    "entity": copy.deepcopy(player["entity"]),
                    "inboxParcelCount": len(ledger["pending"]),
                    "characterCount": len(player.get("characters", {})),
                    "equipCount": len(player.get("equips", {}))}
        return {"successful": successful, "failed": failed, "inventoryStatus": snapshot}
