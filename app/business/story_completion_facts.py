"""Permanent server completion facts, separate from rewards and debug projections.

Only normal settlement emits a fact. Reads, debug flags and historical manual
backfills confer no authority. Tutorial facts never count as ordinary story runs.
"""
from __future__ import annotations

from copy import deepcopy

KEY = "storyCompletionFactsV1"
PROOF_VERSION = "story-completion-v1"
TUTORIAL_POLICY = "tutorial-q0-v2"
EVENT_TYPES = (1, 1, 3, 2, 6, 3, 1, 3, 1, 7)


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
    """Read neutral episode facts; future ordinary producers use their own source."""
    ledger = player.get(KEY, {})
    if ledger.get("schemaVersion") != 1:
        return []
    return [deepcopy(fact) for identity, fact in ledger.get("events", {}).items()
            if isinstance(fact, dict) and fact.get("eventId") == identity
            and fact.get("proofVersion") == PROOF_VERSION and fact.get("unit") == "episode"
            and fact.get("quest") == quest and fact.get("chapter") == chapter
            and ((quest == 0 and chapter == 1 and fact.get("source") == "tutorial_q0")
                 or (quest >= 1 and fact.get("source") == "ordinary_story"))]
