"""Stage 3.2 pure campaign contracts; deliberately NOT registered with runtime.

Table facts are bundle evidence. State, batching and retention are versioned
local policy, not recovered original server behavior. No I/O or DB dependencies.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import re
from typing import Any, Iterable


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def natural(value: Any, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError("integer outside campaign contract")
    return value


@dataclass(frozen=True, order=True)
class ChapterKey:
    quest: int
    episode: int
    chapter: int

    def __post_init__(self) -> None:
        for value, maximum in ((self.quest, 8), (self.episode, 5), (self.chapter, 10)):
            if natural(value, 1) > maximum:
                raise ValueError("chapter outside enabled eight campaigns")

    def __str__(self) -> str:
        return f"story/{self.quest}/{self.episode}/{self.chapter}"

    @classmethod
    def parse(cls, key: str) -> ChapterKey:
        if not isinstance(key, str) or not re.fullmatch(r"story/[1-8]/[1-5]/(?:[1-9]|10)", key):
            raise ValueError("invalid story/q/episode/chapter key")
        return cls(*(int(v) for v in key.split("/")[1:]))

    @property
    def ordinal(self) -> int:
        return (self.quest - 1) * 50 + (self.episode - 1) * 10 + self.chapter - 1


def all_keys() -> tuple[ChapterKey, ...]:
    return tuple(ChapterKey(q, c, a) for q in range(1, 9)
                 for c in range(1, 6) for a in range(1, 11))


def successor(key: ChapterKey) -> ChapterKey | None:
    return all_keys()[key.ordinal + 1] if key.ordinal < 399 else None


def batch_id(key: ChapterKey) -> int:
    if key.quest == 1:
        return 1 if key.episode <= 2 else 2
    return {2: 3, 3: 4, 4: 5, 5: 5, 6: 6, 7: 6, 8: 7}[key.quest]


def is_unlocked(key: ChapterKey, completed: Iterable[str], enabled_batch: int = 7) -> bool:
    """Trusted permanent completion keys only; collection is never a prerequisite."""
    natural(enabled_batch)
    return batch_id(key) <= enabled_batch and {str(k) for k in all_keys()[:key.ordinal]} <= set(completed)


def candidates(row: dict) -> list[tuple[int, list]]:
    result = []
    for slot in range(1, 16):
        event = row.get(f"event{slot}", [0])
        if not isinstance(event, list) or not event:
            raise ValueError("invalid event array")
        if natural(event[0]) > 0:
            if len(event) != 7 or type(event[1]) is not int or event[1] not in {1, 2, 3, 4, 6, 7, 9, 10}:
                raise ValueError("unsupported positive-weight event")
            result.append((slot, deepcopy(event)))
    if not result:
        raise ValueError("empty positive-weight event set")
    return result


def parse_layout(indexes: dict, rows: dict, key: ChapterKey) -> dict:
    """Expand original section counts; -1 is the final ONE paid step, not a Boss."""
    index = indexes.get(f"{key.quest}_{key.episode}", {})
    if (not index.get("enable") or not index.get("clientEnable") or
            key.chapter > natural(index.get("areaCount", 0))):
        raise ValueError("disabled chapter")
    steps = natural(index.get(f"areaStep{key.chapter}"), 1)
    sections, step_sections, costs, bosses = [], [], [], []
    current_cost, section = None, 1
    while len(step_sections) < steps:
        row_id = f"{key.episode}_{key.chapter}_{section}"
        row = deepcopy(rows.get(row_id))
        if not isinstance(row, dict) or row.get("id") != row_id:
            raise ValueError("missing section row")
        count = row.get("stepCount")
        if type(count) is not int or count == 0 or count < -1:
            raise ValueError("invalid section step count")
        if count == -1 and len(step_sections) != steps - 1:
            raise ValueError("end section must be the final indexed step")
        if count != -1 and len(step_sections) + count >= steps:
            raise ValueError("indexed steps require final end section")
        if row.get("cost") != "":
            current_cost = natural(row.get("cost"), 1)
        if current_cost is None:
            raise ValueError("no inherited section cost")
        choices = candidates(row)
        boss = any(e[1] == 7 for _, e in choices)
        if boss and (len(choices) != 1 or choices[0][1][1] != 7):
            raise ValueError("ambiguous mandatory Boss section")
        for _ in range(1 if count == -1 else count):
            step_sections.append(section)
            costs.append(current_cost)
            if boss:
                bosses.append(len(step_sections))
        sections.append(row)
        expected = f"{key.episode}_{key.chapter}_{section+1}"
        if count != -1 and row.get("nextId") != expected:
            raise ValueError("broken section nextId")
        if count == -1:
            break
        section += 1
    if any(r.startswith(f"{key.episode}_{key.chapter}_") and
           int(r.rsplit("_", 1)[1]) > len(sections) for r in rows):
        raise ValueError("unreachable extra section")
    next_key = successor(key)
    expected_end = (f"{next_key.episode}_{next_key.chapter}_1"
                    if next_key and next_key.quest == key.quest else "none")
    if sections[-1].get("nextId") != expected_end:
        raise ValueError("broken terminal nextId")
    mode = ("no_boss_all_steps" if not bosses else "terminal_boss"
            if bosses[-1] == steps else "mid_boss_then_finish")
    return dict(key=str(key), steps=steps, sections=sections, stepSections=step_sections,
                costs=costs, bossSteps=bosses, terminalMode=mode,
                layoutDigest=digest(dict(index=index, sections=sections)))


def new_run(layout: dict, run_id: str) -> dict:
    if not isinstance(run_id, str) or not run_id:
        raise ValueError("run id required")
    return dict(schemaVersion=32, runId=run_id, key=layout["key"], layoutDigest=layout["layoutDigest"],
                step=0, paidMask=0, resolvedMask=0, wonBossSteps=[], pending=None, status="in_progress")


def _validate_run(layout: dict, run: dict) -> None:
    if run.get("key") != layout["key"] or run.get("layoutDigest") != layout["layoutDigest"]:
        raise ValueError("run layout mismatch; retain original layout revision")
    step = natural(run.get("step"))
    if step > layout["steps"] or run.get("paidMask") != (1 << step) - 1:
        raise ValueError("noncontiguous paid steps")
    mask = natural(run.get("resolvedMask"))
    pending = run.get("pending")
    expected = (1 << step) - 1
    if pending:
        expected ^= 1 << (step-1)
        if pending.get("step") != step or step == 0:
            raise ValueError("invalid pending step")
    if mask != expected:
        raise ValueError("unresolved earlier step")
    won = run.get("wonBossSteps")
    if not isinstance(won, list) or len(won) != len(set(won)) or not set(won) <= set(layout["bossSteps"]):
        raise ValueError("invalid Boss wins")
    if set(won) != {b for b in layout["bossSteps"] if mask & (1 << (b-1))}:
        raise ValueError("missing mandatory Boss win")


def can_complete(layout: dict, run: dict) -> bool:
    _validate_run(layout, run)
    return (run.get("status") in {"won_unclaimed", "completed"} and not run.get("pending") and
            run["step"] == layout["steps"] and run["resolvedMask"] == (1 << layout["steps"]) - 1)


def advance_step(layout: dict, run: dict, event_slot: int) -> dict:
    """Called AFTER one atomic debit; caller owns RNG, authentication and receipts."""
    _validate_run(layout, run)
    if run["status"] != "in_progress" or run.get("pending") or run["step"] >= layout["steps"]:
        raise ValueError("run cannot advance")
    natural(event_slot, 1)
    result = deepcopy(run)
    step = result["step"] + 1
    row = layout["sections"][layout["stepSections"][step-1]-1]
    choices = dict(candidates(row))
    if event_slot not in choices:
        raise ValueError("event slot has no positive weight")
    event = choices[event_slot]
    result.update(step=step, paidMask=(1 << step)-1)
    if event[1] in {6, 7}:
        result.update(status="pending_battle", pending=dict(step=step, slot=event_slot,
            eventType=event[1], monsterId=event[3], encounterId=f"{run['runId']}:{step}"))
    else:
        result["resolvedMask"] |= 1 << (step-1)
        if step == layout["steps"]:
            result["status"] = "won_unclaimed"
    return result


def settle_battle(layout: dict, run: dict, encounter_id: str, winner: str) -> dict:
    _validate_run(layout, run)
    pending = run.get("pending")
    if (run["status"] != "pending_battle" or not pending or
            pending["encounterId"] != encounter_id or winner not in {"attacker", "defender"}):
        raise ValueError("battle receipt does not match pending encounter")
    result = deepcopy(run)
    if winner == "defender":
        # Keep pending origin and unresolved bit as loss evidence; never completable.
        result["status"] = "defeated"
    else:
        result["resolvedMask"] |= 1 << (result["step"]-1)
        if pending["eventType"] == 7:
            result["wonBossSteps"].append(result["step"])
        result.update(pending=None, status="won_unclaimed" if result["step"] == layout["steps"] else "in_progress")
    return result


def complete_run(layout: dict, run: dict) -> dict:
    if not can_complete(layout, run):
        raise ValueError("all paid steps and battles must resolve before completion")
    return dict(deepcopy(run), status="completed")


def script_name(key: ChapterKey, suffix: str = "01") -> str:
    if suffix not in {"01", "pending", "explore", "completed"}:
        raise ValueError("unsupported campaign script suffix")
    return f"stqcmp_q{key.quest:02}_e{key.episode:02}_c{key.chapter:02}_{suffix}"


PERMANENT_LEDGERS = ("firstClear", "collection", "episodeRewards", "questRewards", "claims")


def archive_history(save: dict, *, keep_runs: int = 2, keep_reports: int = 8) -> dict:
    """Compact ONLY the opt-in schema32 envelope, never migrate legacy saves.

    Permanent ledgers and unknown fields are preserved verbatim. Caller must
    durably settle rewards/collection into permanent ledgers before completed.
    Old encounter IDs remain below retiredEncounterThrough; never reuse IDs.
    Archived replay returns 'archived', never initiates another battle/reward.
    """
    natural(keep_runs)
    natural(keep_reports)
    if save.get("schemaVersion") != 32 or not all(
            isinstance(save.get("permanent", {}).get(k), dict) for k in PERMANENT_LEDGERS):
        raise ValueError("explicit schema32 permanent ledgers required")
    out = deepcopy(save)
    runs = out.setdefault("runs", {})
    reports = out.setdefault("battleReports", {})
    summaries = out.setdefault("runSummaries", {})
    for run_id, run in runs.items():
        ChapterKey.parse(run["key"])
        natural(run["sequence"], 1)
        if run.get("status") == "completed" and not run.get("rewardsSettled"):
            raise ValueError("cannot archive uncommitted reward state")
    retired = sorted((rid for rid, r in runs.items() if r.get("status") in {"completed", "defeated"}),
                     key=lambda rid: (runs[rid]["sequence"], rid))
    remove = retired[:-keep_runs] if keep_runs else retired
    for rid in remove:
        run = runs.pop(rid)
        summary = summaries.setdefault(run["key"], dict(runs=0, wins=0, losses=0))
        summary["runs"] += 1
        summary["wins" if run["status"] == "completed" else "losses"] += 1
        summary.update(lastRunId=rid, lastSequence=run["sequence"], lastStatus=run["status"], digest=digest(run))
    active = set(runs)
    eligible = []
    for eid, report in reports.items():
        natural(report["sequence"], 1)
        if report["runId"] not in active:
            eligible.append(eid)
    eligible.sort(key=lambda eid: (reports[eid]["sequence"], eid))
    remove_reports = eligible[:-keep_reports] if keep_reports else eligible
    for eid in remove_reports:
        report = reports.pop(eid)
        out["retiredEncounterThrough"] = max(out.get("retiredEncounterThrough", 0), report["sequence"])
    # Replay tombstones cover only missing ids; retained active reports win lookup.
    return out


def report_lookup(save: dict, encounter_id: str, sequence: int) -> dict | None:
    natural(sequence, 1)
    record = save.get("battleReports", {}).get(encounter_id)
    if record is not None:
        if record["sequence"] != sequence:
            raise ValueError("encounter identity mismatch")
        return deepcopy(record)
    if sequence <= save.get("retiredEncounterThrough", 0):
        return dict(status="archived", replayable=False)
    return None
