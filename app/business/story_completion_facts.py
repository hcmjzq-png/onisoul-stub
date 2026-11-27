"""Permanent server completion facts, separate from rewards and debug projections.

Normal settlement emits facts; mission transitions may recover a missing episode
fact from committed area witnesses. Reads and debug flags confer no authority.
Tutorial facts never count as ordinary story runs.
"""
from __future__ import annotations

from copy import deepcopy
import re

KEY = "storyCompletionFactsV1"
PROOF_VERSION = "story-completion-v1"
TUTORIAL_POLICY = "tutorial-q0-v2"
EVENT_TYPES = (1, 1, 3, 2, 6, 3, 1, 3, 1, 7)
STORY_LEDGER = "storyQuestMvpV1"


def record_tutorial(player: dict, life: dict, run: dict, receipt: dict, now: int) -> dict:
    """Validate the paid run and owned victories inside the reward transaction."""
    steps = run.get("paidSteps", [])
    if (life.get("policyVersion") != TUTORIAL_POLICY or run.get("status") != "won_unclaimed"
            or run.get("step") != 10 or len(steps) != 10
            or receipt.get("issuedId") != "tutorial:q0:first"
            or not receipt.get("issued") or receipt.get("sourceTable") != "quest_1_0000_reward"
            or receipt.get("sourceId") != "quest_1_0001_09_001"):
        raise ValueError("tutorial completion requires a normal paid run and settlement")
    for number, step in enumerate(steps, 1):
        operation = life["operations"].get(step.get("operationId"), {})
        if (step.get("step") != number or step.get("expectedStep") != number - 1
                or step.get("cost") != 1 or not step.get("eventEnded")
                or not step.get("sourceDigest") or step.get("event", [0, 0])[1] != EVENT_TYPES[number-1]
                or operation.get("runId") != run["runId"] or operation.get("step") != number):
            raise ValueError("tutorial completion requires all ten paid event proofs")
        if number in (3, 4, 6, 8):
            grant = player.get("storyRewardIssuancesV1", {}).get("tutorial:q0:step:" + str(number), {})
            if (not grant.get("issued") or grant.get("sourceTable") != "quest_1_0000_reward"
                    or grant.get("sourceId") != step["event"][3] or not grant.get("reward")):
                raise ValueError("tutorial completion requires permanent collection grants")
        if number not in (5, 10):
            continue
        encounter = life["encounters"].get(str(step.get("encounterId")), {})
        if (encounter.get("runId") != run["runId"] or encounter.get("step") != number
                or encounter.get("originOperationId") != step["operationId"]):
            raise ValueError("tutorial completion requires owned encounters")
        battle = encounter.get("battle", {})
        legacy = battle.get("legacyReceipt", {})
        if (number == 5 and run.get("legacyPrefix") and legacy.get("policy") == "qa-tutorial-first-turn-v1"
                and legacy.get("winner") == "attacker" and legacy.get("encountId") == 5
                and legacy.get("originOperationId") == step["operationId"]):
            continue
        feed = battle.get("feed", {})
        if (encounter.get("source", [0, 0, 0, ""])[3] != f"q_mons_0000_0{1 if number == 5 else 2}"
                or battle.get("policyVersion") != TUTORIAL_POLICY
                or feed.get("log", {}).get("winner") != "attacker"
                or feed.get("information", {}).get("defender", {}).get("hp") != 0):
            raise ValueError("tutorial completion requires both owned persisted victories")
    collection = player.get("storyRewardIssuancesV1", {}).get("tutorial:q0:collection", {})
    if (not collection.get("issued") or collection.get("sourceTable") != "quest_1_0000_reward"
            or collection.get("sourceId") != "quest_1_0001_04_001"):
        raise ValueError("tutorial completion requires permanent itemComplete settlement")
    event_id = "tutorial_q0:" + run["runId"]
    ledger = player.setdefault(KEY, dict(schemaVersion=1, events={}))
    fact = dict(eventId=event_id, proofVersion=PROOF_VERSION, source="tutorial_q0", unit="episode",
                quest=0, chapter=1, area=1, runId=run["runId"], receiptId=receipt["issuedId"],
                terminalEncounterId=steps[-1]["encounterId"], createdAt=now)
    previous = ledger["events"].get(event_id)
    if previous and previous != fact:
        raise ValueError("completion fact identity conflict")
    ledger["events"][event_id] = deepcopy(fact)
    return fact


def episode_facts(player: dict, quest: int, chapter: int) -> list[dict]:
    """Read permanent episode proofs without promoting counters or UI flags."""
    ledger = _mapping(player.get(KEY))
    if type(ledger.get("schemaVersion")) is not int or ledger["schemaVersion"] != 1:
        return []
    return [deepcopy(fact) for identity, fact in _mapping(ledger.get("events")).items()
            if isinstance(fact, dict) and fact.get("eventId") == identity
            and fact.get("proofVersion") == PROOF_VERSION and fact.get("unit") == "episode"
            and fact.get("quest") == quest and fact.get("chapter") == chapter
            and ((quest == 0 and chapter == 1 and fact.get("source") == "tutorial_q0")
                 or (quest >= 1 and fact.get("source") == "ordinary_story"))]


def _mapping(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _location(value: dict) -> tuple[int, int, int] | None:
    keys = ("quest", "chapter", "area")
    if any(type(value.get(key)) is not int or value[key] < 1 for key in keys):
        return None
    return tuple(value[key] for key in keys)


def area_clear_facts(player: dict) -> list[dict]:
    """Project committed area/run identities without modifying historical saves.

    The original PC distinguishes area and episode completion, but does not
    contain the server's trophy formula. The owner has formally confirmed this
    server's rule: count each settled area run once, including replays. The
    original server source is unavailable; this is not a recovered formula.
    Tutorial/episode facts never become area counts or vice versa.

    Stage 1/2.1 receipts and Stage 2.2 events are already emitted by validated
    settlement. Accept those permanent witnesses, not UI complete flags, raw
    run statuses, reward amounts or client-supplied aggregate counters. Multiple
    witnesses of the same run count once, even after first-reward backfills.
    """
    identities: dict[str, tuple[int, int, int]] = {}
    conflicts: set[str] = set()
    saved = _mapping(player.get(STORY_LEDGER))
    trusted_mvp = type(saved.get("schemaVersion")) is int and saved["schemaVersion"] in (1, 2)
    runs = _mapping(saved.get("runs")) if trusted_mvp else {}

    def add(location: tuple[int, int, int] | None, run_id: object) -> None:
        if location is None or not isinstance(run_id, str) or not run_id:
            return
        # A permanent event can survive raw-run compaction. When the run still
        # exists, contradictory location/status must not confer eligibility.
        if run_id in runs:
            run = _mapping(runs[run_id])
            if (_location(run) != location or run.get("runId") != run_id
                    or run.get("status") not in ("completed", "claimed")):
                conflicts.add(run_id)
                return
        previous = identities.setdefault(run_id, location)
        if previous != location:
            conflicts.add(run_id)

    facts = _mapping(player.get(KEY))
    if type(facts.get("schemaVersion")) is int and facts["schemaVersion"] == 1:
        for identity, raw in _mapping(facts.get("events")).items():
            fact = _mapping(raw)
            if (isinstance(identity, str) and fact.get("eventId") == identity and fact.get("proofVersion") == PROOF_VERSION
                    and fact.get("source") == "ordinary_story" and fact.get("unit") == "area"
                    and isinstance(fact.get("receiptId"), str) and fact["receiptId"]):
                add(_location(fact), fact.get("runId"))

    if trusted_mvp:
        events = saved.get("events")
        for raw in events if isinstance(events, list) else []:
            event = _mapping(raw)
            if event.get("type") in ("areaFirstClear", "areaRepeatClear"):
                location = _location(event)
                # The existing patrol producer is quest1 only. Future producers
                # should emit explicit ordinary_story/unit=area facts instead.
                if location and location[0] == 1:
                    add(location, event.get("runId"))

        receipts = list(_mapping(saved.get("completions")).items())
        receipts.append(("1_1", saved.get("firstClear")))
        for key, raw in receipts:
            if not isinstance(key, str) or len(key) > 23 or not re.fullmatch(r"[1-9]\d*_[1-9]\d*", key):
                continue
            chapter, area = map(int, key.split("_"))
            receipt = _mapping(raw)
            run_id, issued_id = receipt.get("runId"), receipt.get("issuedId")
            if not isinstance(run_id, str) or not run_id:
                continue
            # Historical deferred Stage 2.1 settlements deliberately have no
            # issued=True or reward. They still prove a completed paid run.
            historical = issued_id in ("story-mvp:" + run_id, "story-complete:" + run_id)
            current = (issued_id == f"first:1:{chapter}:{area}" and receipt.get("issued") is True
                       and isinstance(receipt.get("sourceDigest"), str) and receipt["sourceDigest"])
            if historical or current:
                add((1, chapter, area), run_id)

    return [dict(quest=location[0], chapter=location[1], area=location[2], runId=run_id)
            for run_id, location in sorted(identities.items()) if run_id not in conflicts]


def story_quest_clear_times(player: dict) -> int:
    """Authoritative local trophy score; no backfill, migration or second counter."""
    return len(area_clear_facts(player))


def _ordinary_episode_runs(player: dict, quest: int, chapter: int) -> dict[str, str]:
    """Require ten distinct settled areas in this exact quest/episode.

    Reuse the permanent, deduplicated settlement authority used by trophies,
    but group by area rather than counting runs. This also accepts historical
    Stage 1/2.1 receipts and compacted runs, never raw victories or UI flags.
    """
    runs = {}
    for fact in area_clear_facts(player):
        if (fact["quest"], fact["chapter"]) == (quest, chapter) and 1 <= fact["area"] <= 10:
            runs.setdefault(str(fact["area"]), fact["runId"])
    return runs if set(runs) == {str(area) for area in range(1, 11)} else {}


def episode_complete(player: dict, quest: int, chapter: int) -> bool:
    """Shared read-only predicate for native flags and storyQuestClear missions.

    A committed episode fact remains permanent, including after raw history
    compaction. Without one, only all ten distinct ordinary area witnesses can
    establish eligibility. Tutorial quest0 keeps its separate normal proof.
    """
    if type(quest) is not int or type(chapter) is not int or not (0 <= quest <= 9999 and 1 <= chapter <= 5):
        return False
    return bool(episode_facts(player, quest, chapter) or (quest > 0 and _ordinary_episode_runs(player, quest, chapter)))


def record_ordinary_episode(player: dict, quest: int, chapter: int, now: int) -> dict | None:
    """Stamp once inside settlement/mission transactions, never issue a reward."""
    if type(quest) is not int or type(chapter) is not int or not (1 <= quest <= 9999 and 1 <= chapter <= 5):
        return None
    existing = episode_facts(player, quest, chapter)
    if existing:
        return existing[0]  # Preserve the original identity, timestamp and provenance.
    runs = _ordinary_episode_runs(player, quest, chapter)
    if not runs:
        return None
    ledger = player.setdefault(KEY, dict(schemaVersion=1, events={}))
    if (not isinstance(ledger, dict) or type(ledger.get("schemaVersion")) is not int
            or ledger["schemaVersion"] != 1 or not isinstance(ledger.get("events"), dict)):
        raise ValueError("invalid story completion fact ledger")
    event_id = f"ordinary_story:episode:{quest}:{chapter}"
    if event_id in ledger["events"]:
        raise ValueError("completion fact identity conflict")
    fact = dict(eventId=event_id, proofVersion=PROOF_VERSION, source="ordinary_story", unit="episode",
                quest=quest, chapter=chapter, areaRunIds=runs, createdAt=now)
    ledger["events"][event_id] = deepcopy(fact)
    return fact


def record_ordinary_area(player: dict, run: dict, receipt_id: str, now: int) -> dict:
    """Internal local-policy fact, emitted only by validated normal settlement."""
    if run.get("status") not in ("completed", "claimed") or not _location(run) or not receipt_id:
        raise ValueError("ordinary area fact requires committed settlement")
    quest, chapter, area = _location(run)
    identity = f"ordinary_story:area:{quest}:{chapter}:{area}:{run['runId']}"
    ledger = player.setdefault(KEY, dict(schemaVersion=1, events={}))
    return ledger["events"].setdefault(identity, dict(eventId=identity, proofVersion=PROOF_VERSION,
        source="ordinary_story", unit="area", questType="story", quest=quest, chapter=chapter, area=area,
        runId=run["runId"], receiptId=receipt_id, createdAt=now))


def record_ordinary_quest(player: dict, quest: int, now: int) -> dict | None:
    if not all(episode_complete(player, quest, c) for c in range(1, 6)):
        return None
    identity = f"ordinary_story:quest:{quest}"
    ledger = player.setdefault(KEY, dict(schemaVersion=1, events={}))
    return ledger["events"].setdefault(identity, dict(eventId=identity, proofVersion=PROOF_VERSION,
        source="ordinary_story", unit="quest", questType="story", quest=quest, createdAt=now))
