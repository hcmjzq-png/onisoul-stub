"""Explicit end-of-event command, NEVER called by a GET.

Local policy: competition ranks (1,1,3), same-country positive scores from
actors who attacked; registration alone and zero damage earn no ranking award.
Freeze under the same event lock as battle/end; then one player + event per
transaction, so large events don't exceed the storage lock footprint. Every
grant, parcel, claim and receipt commits together. Interrupted runs resume.
"""
from copy import deepcopy
from random import Random
from typing import Any, Callable, TYPE_CHECKING

from app.business.card_issuance import CardChannel, CardIssuance
from app.business.collection_rewards import CollectionServices
from app.business.gigantic_reward_tables import fixed_reward, freeze_tables, gain_percent
from app.business.gigantic_schedule import event_order
from app.business.rankings_aggregation import ranked
from app.business.reward_delivery import RewardDelivery, grant_or_parcel

KEY = ("gigantic_raids_v1", "events")
LEDGER = "giganticRaidsV1"
POWER_GAIN_SECONDS = 24 * 60 * 60

if TYPE_CHECKING:
    from app.business.gigantic_raids import GiganticRaids


def power_country_ranks(countries: dict) -> list[dict]:
    """A final-stage kill leaves HP at zero; earlier ones advance the stage."""
    rows = []
    for country, boss in countries.items():
        kills = boss["phase"] - 1 + int(boss["hp"] == 0)
        if kills > 0:
            rows.append(dict(country=country, score=kills))
    return ranked(rows, national=True)


def power_records(event: dict, rows: list[dict]) -> dict:
    close = event["close"]
    return {row["countryId"]: dict(eventId=event["id"], countryId=row["countryId"],
        rank=int(row["rank"]), gainPercent=gain_percent(event, int(row["rank"])),
        eligibleFrom=close, validFrom=close, validUntil=close + POWER_GAIN_SECONDS)
        for row in rows}


def country_gains(store: dict, country: str, now: int) -> list[dict]:
    """One percentage applies per country. Reproject legacy frozen outcomes on read."""
    output = []
    for event in sorted(store.get("events", {}).values(), key=event_order):
        frozen = event.get("settlement")
        if frozen is None:
            continue
        records = frozen["nationalPowerGains"] if "powerCountryRanks" in frozen else power_records(
            event, power_country_ranks(frozen["countries"]))
        record = records.get(country)
        if record is not None:
            output.append({**record, "active": False, "status": (
                "scheduled" if now < record["validFrom"] else
                "expired" if now >= record["validUntil"] else "superseded")})

    winner = max((r for r in reversed(output) if r["status"] == "superseded"), default=None,
                 key=lambda r: (r["gainPercent"], r["validFrom"]))
    if winner is not None:
        winner.update(active=True, status="active")
    return output


class GiganticSettlement:
    def __init__(self, raids: "GiganticRaids", *, atomic: Callable[..., Any] | None=None) -> None:
        self.raids, self.service = raids, raids.service
        self.atomic = atomic or raids.atomic

    def freeze(self, event: dict, now: int) -> dict:
        if now < event["close"]:
            raise ValueError("gigantic settlement requires a closed event")
        if "settlement" in event:
            return event["settlement"]
        # Legacy events fix their first observed table version at freeze time.
        if "rewardTables" not in event:
            event["rewardTables"] = freeze_tables()
        tables = event["rewardTables"]
        delivery = RewardDelivery(self.service)
        # Validate EVERY slot in EVERY tier, including tiers with no winner.
        for row in tables["rewards"].values():
            delivery.validate(fixed_reward(row))
        frozen = dict(at=now, countries=deepcopy(event["countries"]), users={},
                      ranks={}, rewardVersion=tables["sha256"])
        frozen["targets"] = [dict(rule=deepcopy(rule), definition=deepcopy(
            self.raids.definition("reward06_trophy", rule["clearReward"])))
            for rule in self.raids.trophy_rules()]
        frozen["extraPool"] = deepcopy(self.raids.extra_table("reward15_gigantic"))
        for country in frozen["countries"]:
            frozen["ranks"][country] = {field: self.raids.ranked(frozen, field, country=country)
                for field in ("contribution", "maxDamage")}
        frozen["countryRanks"] = self.raids.ranked(frozen, "contribution", True)
        frozen["powerCountryRanks"] = power_country_ranks(frozen["countries"])
        frozen["nationalPowerGains"] = power_records(event, frozen["powerCountryRanks"])
        event["settlement"] = frozen
        return frozen

    @staticmethod
    def identity(event: dict, country: str, pid: str, category: str) -> str:
        return "gigantic-settlement:" + ":".join((event["id"], country, pid, category))

    def issue(self, player: dict, event: dict, country: str, category: str,
              rewards: dict, now: int, **source: Any) -> dict:
        pid = player["entity"]["playerId"]
        key = self.identity(event, country, pid, category)
        ledger = player[LEDGER]["events"][event["id"]]
        saved = ledger.get("settlementReceipts", {}).get(key)
        if saved:
            return saved
        reference = ":".join((event["id"], category, source["rewardId"]))
        overflow = grant_or_parcel(self.service, player, rewards, issuance_id=key,
            authority="gigantic-settlement", reference=event["id"], created_time=now,
            card_issuance=CardIssuance(CardChannel.GIGANTIC, reference))
        receipt = dict(eventId=event["id"], countryId=country, playerId=pid,
            category=category, status="issued", rewards=deepcopy(rewards),
            toInbox=deepcopy(overflow), at=now, rewardVersion=event["rewardTables"]["sha256"], **source)
        player[LEDGER]["events"][event["id"]].setdefault("settlementReceipts", {})[key] = receipt
        return receipt

    def settle_player(self, player: dict, event: dict, country: str, now: int) -> bool:
        pid, eid = player["entity"]["playerId"], event["id"]
        mine = player.get(LEDGER, {}).get("events", {}).get(eid)
        if not mine or mine["country"] != country:
            raise ValueError("gigantic settlement enrollment snapshot mismatch")
        for category, tiers in event["rewardTables"]["tiers"].items():
            mine_rank = next((r["rank"] for r in event["settlement"]["ranks"][country][category]
                              if r["playerId"] == pid), -1)
            tier = next((t for t in tiers if t["low"] <= mine_rank <= t["high"]), None)
            if tier:
                self.issue(player, event, country, category,
                    fixed_reward(event["rewardTables"]["rewards"][tier["reward"]]), now,
                    rank=mine_rank, rewardId=tier["reward"])
        # Original nine target rights survive resultClose and migration.
        for target in event["settlement"]["targets"]:
            rule = target["rule"]
            mine = player[LEDGER]["events"][eid]
            if rule["id"] in mine["claims"] or mine["points"] < rule["clearAmount"]:
                continue
            rewards = self.raids.target_reward(rule, country,
                definition=target["definition"],
                random_number=Random(self.identity(event, country, pid, "target:" + rule["id"])).randrange)
            result = self.issue(player, event, country, "target:" + rule["id"], rewards, now,
                rewardId=rule["clearReward"])
            player[LEDGER]["events"][eid]["claims"][rule["id"]] = deepcopy(result)
        # Historical lucky/participation pending entries are separate awards.
        pending = False
        for key in list(player[LEDGER]["events"][eid].get("extraRewards", {})):
            receipt = player[LEDGER]["events"][eid]["extraRewards"][key]
            if receipt["status"] != "pending":
                continue
            pool = event["settlement"]["extraPool"]
            # Missing references may be restored later; known rows stay frozen.
            if receipt["rewardId"] not in pool:
                restored = self.raids.extra_table("reward15_gigantic").get(receipt["rewardId"])
                if restored is not None:
                    pool[receipt["rewardId"]] = deepcopy(restored)
            definition = deepcopy(pool.get(receipt["rewardId"]))
            if definition is None:
                pending = True  # retain the original entitlement, never pretend issued
                continue
            for i in range(1, 11):
                if definition.get(f"itemId{i}") not in (None, "", "none") and definition.get(f"group{i}") == "none":
                    if (definition.get(f"ratio{i}min"), definition.get(f"ratio{i}max")) != (100, 100):
                        raise ValueError("unsupported gigantic pending reward probability")
                    definition[f"group{i}"] = f"fixed_slot_{i}"
            rewards = CollectionServices(self.service, random_number=Random(
                self.identity(event, country, pid, "pending:" + key)).randrange).reward(
                    receipt["rewardId"], country, table="reward15_gigantic", definition=definition)
            result = self.issue(player, event, country, "pending:" + key, rewards, now,
                rewardId=receipt["rewardId"])
            player[LEDGER]["events"][eid]["extraRewards"][key].update(status="issued",
                reward=deepcopy(rewards), toInbox=deepcopy(result["toInbox"]),
                settledBy="event-settlement", rewardSource=deepcopy(pool[receipt["rewardId"]]))
        # Basic reward unresolved random/independent slots remain durable rights.
        return not pending and not any(r.get("status") == "pending"
            for r in player[LEDGER]["events"][eid].get("basicRewards", {}).values())

    def run(self, event_id: str | None = None) -> dict:
        """Service/operator entry: call before login/query, or after local end.

        No public GET invokes this. Freeze transaction is short; each actor's
        receipts and inventory are atomic. Workers/restarts serialize on the
        storage-defined player/event locks, without a global all-players lock.
        """
        with self.atomic(shared_keys=(KEY,)) as unit:
            store = unit.records[KEY]
            if not store:
                if event_id is not None:
                    raise ValueError("unknown gigantic settlement event")
                return {}
            now = int(self.raids.clock())  # time after acquisition
            if event_id is not None and event_id not in store["events"]:
                raise ValueError("unknown gigantic settlement event")
            events = [e for e in store["events"].values()
                      if (event_id is None or e["id"] == event_id) and e["close"] <= now]
            if event_id is not None and not events:
                raise ValueError("gigantic settlement requires a closed event")
            jobs = []
            for event in events:
                frozen = self.freeze(event, now)
                jobs.extend((event["id"], country, pid) for country, boss in frozen["countries"].items()
                            for pid in boss["members"] if frozen["users"].get(pid) != "complete")
            summaries = {e["id"]: deepcopy(e["settlement"]["users"]) for e in events}
        for eid, country, pid in jobs:
            with self.atomic(player_ids=(pid,), shared_keys=(KEY,)) as unit:
                event = unit.records[KEY]["events"][eid]
                if event["settlement"]["users"].get(pid) == "complete":
                    summaries[eid][pid] = "complete"
                    continue
                player = unit.players[pid]
                done = self.settle_player(player, event, country, int(self.raids.clock()))
                status = "complete" if done else "pending"
                event["settlement"]["users"][pid] = status
                summaries[eid][pid] = status
        return summaries
