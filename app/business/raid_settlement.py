"""Explicit ordinary-raid settlement; never invoked from ranking reads.

Source rows are bundled unchanged with SHA256 provenance. Period boundaries,
competition ties, latest scoring-country membership and Fix participation awards
are local policies, not a recovered original distribution algorithm.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
from typing import Any

from app import db
from app.business.card_issuance import CardChannel, CardIssuance
from app.business.local_compat.local_turf_campaign import read_record
from app.business.player_services import integer
from app.business.reward_delivery import grant_or_parcel

TZ = timezone(timedelta(hours=8))
RANK_KEY = ("raid_rankings_v1", "scores")
SETTLEMENT_NS = "raid_settlement_v1"
RECEIPT_WINDOW = 7 * 86400
RECEIPT_KEEP = 128
ARCHIVE_TRIGGER = 512


def archive_key(pid: str) -> tuple[str, str]:
    return "raid_receipt_archive_v1", pid


def operation_digest(operation: str) -> str:
    return sha256(operation.encode()).hexdigest()


def read_rankings() -> dict:
    """SELECT only: even an absent ranking record must not be reserved on GET."""
    with db.connection() as con, con.cursor() as cursor:
        return read_record(cursor, RANK_KEY)


def archive_receipts(ledger: dict, archive: dict, now: int) -> None:
    """Bound full feeds, never active/unsettled or recent replay protection.

    Old operation hashes retain their exact intents in a lightweight shared
    archive forever. Monotonic encounter indices refuse ancient entries after
    feeds are dropped; operation IDs remain bound to their original intents.
    Unknown legacy records stay intact until there is positive closure evidence.
    """
    receipts = ledger["receipts"]
    if len(receipts) <= ARCHIVE_TRIGGER:
        return
    for receipt in receipts.values():
        if (receipt.get("settlementVersion") == 1 and not receipt.get("settled")
                and receipt.get("limitDate", now) < now - RECEIPT_WINDOW):
            # Version 1 defeats pay everyone in the HP transaction. Once its
            # deadline passes this receipt cannot have any unpaid final award.
            receipt.update(settled=True, closedAt=receipt["limitDate"])
    eligible = sorted((r.get("closedAt", now), key) for key, r in receipts.items()
        if r.get("settled") is True and r.get("closedAt", now) < now - RECEIPT_WINDOW)
    retired = set()
    for _closed, key in eligible[:max(0, len(receipts) - RECEIPT_KEEP)]:
        receipt = receipts.pop(key)
        owner, index = receipt["owner"], receipt["entryIndex"]
        watermarks = archive.setdefault("retiredThrough", {})
        watermarks[owner] = max(watermarks.get(owner, 0), index)
        archive["count"] = archive.get("count", 0) + 1
        archive["digest"] = sha256((archive.get("digest", "") + key +
            json.dumps(receipt["feed"], sort_keys=True, separators=(",", ":"))).encode()).hexdigest()
        retired.add((owner, index))
    operations = ledger.get("operations", {})
    for operation in list(operations):
        if tuple(operations[operation][:2]) in retired:
            archive.setdefault("operations", {})[operation_digest(operation)] = operations.pop(operation)


@lru_cache(maxsize=1)
def source_tables() -> dict:
    root = Path(__file__).with_name("raid_data")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    tables = {}
    for name, info in manifest["tables"].items():
        raw = (root / (name + ".json")).read_bytes()
        if sha256(raw).hexdigest() != info["subsetSha256"]:
            raise ValueError("raid reward source checksum mismatch")
        tables[name] = json.loads(raw)
    return tables


def fixed_rewards(row: dict) -> dict[str, int]:
    """All occupied original slots are guaranteed fixed awards in these rows."""
    rewards = {}
    for i in range(1, 11):
        code = row.get(f"itemId{i}")
        if code in (None, "", "none"):
            continue
        count = integer(row[f"count{i}min"], 1)
        if (row[f"group{i}"] != "none" or row[f"ratio{i}min"] != 100
                or row[f"ratio{i}max"] != 100 or row[f"count{i}max"] != count):
            raise ValueError("raid ranking reward is not a fixed original slot")
        rewards[code] = rewards.get(code, 0) + count
    if not rewards:
        raise ValueError("empty raid ranking reward")
    return rewards


def ranked(rows: list[dict], identity: str) -> list[dict]:
    rows.sort(key=lambda row: (-row["score"], row[identity]))
    previous, rank = None, 0
    for i, row in enumerate(rows, 1):
        if row["score"] != previous:
            rank = i
        previous, row["rank"] = row["score"], rank
    return rows


class _SourceCatalog:
    def __init__(self, catalog: Any) -> None:
        self.catalog = catalog

    def load(self, name: str) -> dict:
        rows = source_tables().get(name.removesuffix(".json"))
        return rows if rows is not None else self.catalog.load(name)


class _SourceService:
    """Pin reward validation to the unchanged, self-contained original rows.

    Capacity/character allocation still use the existing gameplay service;
    global catalog and other modes are never replaced or mutated.
    """
    def __init__(self, service: Any) -> None:
        self.service, self.catalog = service, _SourceCatalog(service.catalog)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.service, name)


class RaidSettlement:
    """Operator/job entry point: freeze first, then atomically deliver per user.

    A crash may leave a frozen, partially paid period. Calling settle_period
    again resumes it. Every user's inventory, parcel and period receipt commit
    together, with at most one player and one shared record locked per payment.
    No scheduler, network route or client query implicitly starts settlement.
    """
    def __init__(self, raid: Any) -> None:
        self.raid, self.service, self.atomic = raid, raid.service, raid.atomic
        self.delivery_service = _SourceService(self.service)

    def period(self, kind: str, start: str) -> tuple[date, date, tuple[str, str]]:
        if kind not in ("daily", "weekly", "national"):
            raise ValueError("raid period must be daily, weekly or national")
        begins = date.fromisoformat(start)
        if str(begins) != start or (kind != "daily" and begins.weekday() != 0):
            raise ValueError("raid week starts on Monday; use canonical ISO dates")
        ends = begins + timedelta(days=1 if kind == "daily" else 7)
        if datetime.fromtimestamp(self.raid.clock(), TZ).date() < ends:
            raise ValueError("raid period has not ended")
        return begins, ends, (SETTLEMENT_NS, kind + ":" + start)

    def freeze(self, kind: str, start: str) -> dict:
        _begins, ends, key = self.period(kind, start)
        with self.atomic(player_ids=(), shared_keys=(RANK_KEY, key)) as unit:
            snapshot = unit.records[key]
            if snapshot is None:
                rows = []
                for pid, value in (unit.records[RANK_KEY] or {}).get("players", {}).items():
                    score = sum(v for d, v in value["days"].items() if start <= d < str(ends))
                    if score:
                        rows.append(dict(playerId=pid, country=value["country"], score=score))
                ranked(rows, "playerId")
                countries = {}
                for row in rows:
                    countries[row["country"]] = countries.get(row["country"], 0) + row["score"]
                national = ranked([dict(country=c, score=v) for c, v in countries.items()], "country")
                if kind != "national":
                    for country in countries:
                        ranked([r for r in rows if r["country"] == country], "playerId")
                awards = self.awards(kind, rows, national)
                snapshot = dict(_revision=0, kind=kind, start=start, end=str(ends),
                    frozenAt=int(self.raid.clock()), rows=rows, countries=national,
                    awards=awards, paid={}, policy="raid-settlement-v1")
                unit.records[key] = snapshot
        return deepcopy(snapshot)

    def awards(self, kind: str, rows: list[dict], countries: list[dict]) -> dict:
        tables = source_tables()
        rules, rewards = tables["ranking_reward"], tables["reward08_ranking_current"]
        awards: dict[str, dict] = {}

        def add(pid: str, category: str, rank: int, ranking_id: str = "") -> None:
            matching = [r for r in rules.values() if r["category"] == category
                and r["rankingId"] == ranking_id and r["low"] <= rank <= r["high"]]
            if len(matching) > 1:
                raise ValueError("ambiguous raid ranking reward band")
            if matching:
                rule = matching[0]
                target = awards.setdefault(pid, {"rules": [], "rewards": {}})
                target["rules"].append(rule["id"])
                for code, count in fixed_rewards(rewards[rule["reward"]]).items():
                    target["rewards"][code] = target["rewards"].get(code, 0) + count

        if kind in ("daily", "weekly"):
            category = "raidBoss_personal_daily" if kind == "daily" else "raidBoss_personal"
            # PC Prefecture ranking is per country, including competition ties.
            for country in {r["country"] for r in rows}:
                for row in ranked([dict(r) for r in rows if r["country"] == country], "playerId"):
                    add(row["playerId"], category, row["rank"])
        else:
            # Active original ranking.json selects 050002; 050001 is disabled.
            for row in rows:
                add(row["playerId"], "raidBoss_national", row["rank"], "RANKING_050002")
                country_rank = next(c["rank"] for c in countries if c["country"] == row["country"])
                add(row["playerId"], "raidBossNationalCountry", country_rank)
        return awards

    def settle_period(self, kind: str, start: str) -> dict:
        snapshot = self.freeze(kind, start)
        key = (SETTLEMENT_NS, kind + ":" + start)
        for pid in sorted(snapshot["awards"]):
            with self.atomic(player_ids=(pid,), shared_keys=(key,)) as unit:
                current = unit.records[key]
                if pid in current["paid"]:
                    continue
                player = unit.players[pid]
                if not player.get("entity", {}).get("created"):
                    raise ValueError("created raid ranking recipient required")
                award = current["awards"][pid]
                identity = "raid-ranking:" + kind + ":" + start + ":" + pid
                scope = ":".join((kind, start, *sorted(award["rules"])))
                inbox = grant_or_parcel(self.delivery_service, player, award["rewards"],
                    issuance_id=identity, authority="raid-ranking", reference=identity,
                    created_time=current["frozenAt"], card_issuance=CardIssuance(CardChannel.RAID_RANKING, scope))
                current["paid"][pid] = dict(toInbox=inbox)
        with self.atomic(player_ids=(), shared_keys=(key,)) as unit:
            current = unit.records[key]
            current["complete"] = current["paid"].keys() == current["awards"].keys()
        return deepcopy(current)
