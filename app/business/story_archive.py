"""Local retention policy for the deployed storyQuestMvpV1 save, not a new save.

Permanent first/collection/episode/quest receipts, historical component flags,
and all unsettled runs are untouched. Retired operation identities are small
tombstones: exact historical retry protection necessarily grows with intents.
Only recent debug feeds remain; an expired battle retry fails without mutation.
"""
from __future__ import annotations

from copy import deepcopy
from math import isfinite

from app.business.story_rewards import LEDGER, digest
from app.business.player_services import integer

KEY = "storyQuestMvpV1"


def outcome(record: dict, order: int) -> tuple[float, int, str] | None:
    feed = record.get("battle", {}).get("feed", {})
    try:
        if isinstance(feed["log"]["time"], bool):
            return None
        stamp = float(feed["log"]["time"])
        winner = feed["log"]["winner"]
        integer(feed["information"]["attacker"]["totalDamage"], 0, 2**53)
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    if not isfinite(stamp) or winner not in ("attacker", "defender"):
        return None
    return stamp, record.get("historySequence", order), winner


def compact_story(player: dict, *, keep_runs: int = 2, keep_reports: int = 8) -> None:
    saved = player.get(KEY, {})
    runs, records = saved.get("runs", {}), saved.get("encounterRecords", {})
    keep_runs, keep_reports = max(1, keep_runs), max(0, keep_reports)
    eligible = []
    anchors = set(saved.get("areaRunIds", {}).values()) | {saved.get("currentRunId")}
    for rid, run in list(runs.items()):
        status = {"claimed": "completed", "lost": "defeated"}.get(run.get("status"), run.get("status"))
        if run.get("archived") and rid not in anchors:
            del runs[rid]
            continue
        if run.get("archived") or status not in ("completed", "defeated"):
            continue
        q, c, a = run.get("quest", 1), run.get("chapter"), run.get("area")
        first = player.get(LEDGER, {}).get(f"first:{q}:{c}:{a}", {})
        battles = [r for r in records.values() if r.get("runId") == rid]
        legacy = run.get("battle") if not battles else None
        pending_rewards = any(not receipt.get("issued") for identity, receipt in player.get(LEDGER, {}).items()
                              if identity.startswith(f"story-event:{rid}:") or identity == f"clear:{rid}")
        if ((status == "completed" and (not first.get("issued") or not first.get("originalFullRewardIssued")))
                or any(not component.get("issued") for component in first.get("components", {}).values())
                or pending_rewards
                or (legacy and (legacy.get("rewardStatus") != "issued" or not run.get("encounterId")))
                or any(not r.get("battle") or r["battle"].get("rewardStatus") != "issued"
                       or any(not v.get("issued") for v in r["battle"].get("rewardReceipts", [])) for r in battles)):
            continue
        if legacy:
            records[str(run["encounterId"])] = dict(runId=rid, step=run.get("maxStep", run.get("step")), battle=deepcopy(legacy))
        sequence = run.get("runSequence", 0)
        created = run.get("createdAt")
        if type(created) not in (int, float) or not isfinite(created):
            created = (run.get("paidSteps") or [{}])[0].get("createdAt", 0)
        if type(created) not in (int, float) or not isfinite(created):
            created = 0
        first_battle = min((r["historySequence"] for r in battles if type(r.get("historySequence")) is int),
                           default=0)
        eligible.append((sequence, created, first_battle, rid))
    # MySQL JSON round-trips can reorder object keys. New runs have a durable
    # creation sequence. Older runs use creation/paid-step time and battle
    # sequence when available, with the ID breaking otherwise unknowable ties.
    retiring = sorted(eligible)[:-keep_runs]
    if not retiring:
        return
    debug = saved.setdefault("archivedReports", {})
    summaries = saved.setdefault("runSummaries", [])
    retired = saved.setdefault("retiredOperations", {})
    # Freeze original insertion order before removing any legacy records.
    for order, record in enumerate(records.values(), 1):
        record.setdefault("historySequence", order)
    for _, _, _, rid in retiring:
        run = runs[rid]
        q, c, a = run["quest"], run["chapter"], run["area"]
        area = f"{c}_{a}" if q == 1 else f"story:{q}:{c}:{a}"
        if run.get("foundItems"):
            saved.setdefault("collections", {})[area] = sorted(
                set(saved.get("collections", {}).get(area, [])) | set(run["foundItems"]))
        summaries.append(dict(runId=rid, quest=run["quest"], chapter=run["chapter"], area=run["area"], status=run["status"],
                              sourceDigest=run.get("sourceDigest"), digest=digest(run)))
        for operation, receipt in list(saved.get("operations", {}).items()):
            if receipt.get("runId") == rid:
                retired[operation] = True
                del saved["operations"][operation]
        for eid, record in list(records.items()):
            if record.get("runId") != rid:
                continue
            battle = record.get("battle", {})
            debug[eid] = dict(runId=rid, step=record.get("step"), battle=deepcopy(battle))
            result = outcome(record, 0)
            if result:
                saved.setdefault("archivedBattleOutcomes", {})[eid] = list(result)
            saved.get("encounters", {}).pop(eid, None)
            del records[eid]
            # These are delivered per-run rewards, protected by the operation
            # and encounter tombstones, not first/collection/aggregate rights.
            for issuance in list(player.get(LEDGER, {})):
                if issuance.startswith(f"battle:{eid}:") and player[LEDGER][issuance].get("issued"):
                    del player[LEDGER][issuance]
        for issuance in list(player.get(LEDGER, {})):
            if (issuance.startswith(f"story-event:{rid}:") or issuance == f"clear:{rid}") and player[LEDGER][issuance].get("issued"):
                del player[LEDGER][issuance]
        # A small latest-area anchor supports progress and first-clear healing.
        # Superseded runs survive only as permanent area completion facts.
        if rid in saved.get("areaRunIds", {}).values() or rid == saved.get("currentRunId"):
            runs[rid] = {k: deepcopy(run[k]) for k in (
                "runId", "quest", "type", "chapter", "area", "status", "step", "rewardSeed",
                "sourceDigest", "policyVersion", "schemaVersion", "maxStep") if k in run}
            runs[rid]["archived"] = True
        else:
            del runs[rid]
    del summaries[:-keep_runs]
    while len(debug) > keep_reports:
        del debug[next(iter(debug))]
    # Fold only the chronological prefix. A parked active run can have an early
    # battle followed by other completed runs: keep small outcomes across that
    # gap until it closes, preserving wins/streak without retaining full feeds.
    remaining = [value for order, record in enumerate(records.values(), 1) if (value := outcome(record, order))]
    cutoff = min((value[:2] for value in remaining), default=(float("inf"), 0))
    outcomes = saved.get("archivedBattleOutcomes", {})
    aggregate = saved.setdefault("archivedBattles", dict(totalWin=0, consecutiveWin=0))
    for eid, value in sorted(list(outcomes.items()), key=lambda entry: tuple(entry[1][:2])):
        if tuple(value[:2]) >= cutoff:
            break
        won = value[2] == "attacker"
        aggregate["totalWin"] += int(won)
        aggregate["consecutiveWin"] = aggregate["consecutiveWin"] + 1 if won else 0
        del outcomes[eid]
