"""Additional disposable-account checks inside the shared live-local harness."""
from copy import deepcopy
from secrets import token_hex
from unittest.mock import patch

from app import state
from app.business.decks import character_id
from app.business.story_policy import StoryPolicy
from app.business.story_quest import StoryQuest, KEY
from app.business.story_rewards import StoryRewards, LEDGER, FIXED, SKILL_EXP
from tools.story_stage21_preflight import live_check as chain_check


def cross_mode_reads(catalog, service, call, pid, result):
    before = state.load(pid)
    for api, params in (
        ("battle/getRaidBossEntries", {}),
        ("battle/getSelfRecord", dict(matchingType="vs")),
        ("common/getEventStatuses", {}),
        ("auction/auctionResourceSale", {}),
        ("auction/auctionStatus", {}),
        ("auction/auctionResourceBrowse", dict(page_index="0", item_per_page="300", sortby="credit", order="ascending")),
    ):
        call(api, params)
    tutorial = dict(questType="story", questId=0, chapterId=1, areaId=1)
    tutorial_result = call("quest/openQuest", tutorial, failure=True)
    assert "bootstrap" in tutorial_result["errorReason"]
    after = state.load(pid)
    assert after[KEY] == before[KEY] and after[LEDGER] == before[LEDGER]
    result["crossModeReadRegressions"] = dict(raid=True, normalVs=True, gigantic=True, market=True,
        tutorialBootstrapRejectionPreserved=True, storyLedgerUnchanged=True,
        scope="native reads and wrong-mode battle rejection; plain build_registry has no tutorial bootstrap; not GUI combat acceptance")


def additional(catalog, service, call, pid, result):
    engine, policy = StoryRewards(service), StoryPolicy(service)
    claim = dict(questType="story", questId=1, chapterId=1, areaId=1)
    # Only the disposable QA account is edited; the original owner snapshot is
    # private and never restored over concurrent owner activity.
    with state.atomic(player_ids=(pid,)) as unit:
        p = unit.players[pid]
        old = deepcopy(p[KEY]["firstClear"])
        old["components"] = {k: dict(issued=True, issuedId="legacy-abc", itemId=v[0], count=v[1]) for k,v in FIXED.items()}
        old["components"].update(D=dict(issued=False, reason="deferred-stage22"), none=dict(issued=False, reason="deferred-stage22"))
        old["originalFullRewardIssued"] = False
        p[KEY]["firstClear"] = old
        p[KEY]["completions"]["1_1"] = deepcopy(old)
        p[LEDGER].pop("first:1:1:1")
    before = state.load(pid)
    upgraded = call("quest/checkCompleteQuestEx", claim)
    assert not (set(upgraded["reward"]["area"]) & {v[0] for v in FIXED.values()})
    assert state.load(pid)["resources"]["gold"]["amount"] == before["resources"]["gold"]["amount"]
    frozen = state.load(pid)
    assert not call("quest/checkCompleteQuestEx", claim)["reward"]["area"]
    assert state.load(pid) == frozen
    result["legacyAbcProtected"] = True
    with state.atomic(player_ids=(pid,)) as unit:
        p = unit.players[pid]
        p[LEDGER].pop("first:1:1:2")
        p[KEY]["completions"]["1_2"]["components"] = dict(firstClear=dict(issued=False, reason="deferred-stage22"))
    later = dict(claim, areaId=2)
    assert call("quest/checkCompleteQuestEx", later)["reward"]["area"]
    assert not call("quest/checkCompleteQuestEx", later)["reward"]["area"]
    result["legacyLaterAreaBackfill"] = True

    # A learned original non-battle skill isolates EXP growth from combat effects.
    skill_id, skill = next((k, r) for k,r in catalog.load("skill").items()
        if r.get("type") != "battle" and r.get("changeLevel", 0) > 1 and r.get("changeId") == "none")
    with state.atomic(player_ids=(pid,)) as unit:
        p = unit.players[pid]
        p[KEY]["collections"].pop("1_1", None)
        for run in p[KEY]["runs"].values():
            if (run["chapter"], run["area"]) == (1, 1):
                run["foundItems"] = []
        key = character_id(next(v for v in p["decks"]["quest"]["0"]["ids"].values() if v != "empty"))
        p["characters"][key]["skills"] = {"0": dict(id=skill_id, level=1, exp=0, learning=1, visible=True)}
    operation, repeats, payments, skill_payments = 100000, 0, 0, 0
    source = catalog.load("quest_1_0001")["1_1_1"]
    targets = [source[f"item{i}"] for i in range(1, 5)]
    modes = set()
    for target in targets:
        if target in StoryQuest.found_items(state.load(pid), 1, 1):
            continue
        # Search a deterministic seed, then execute the untouched original event
        # and reward interpreter. No found flag or reward result is injected.
        seed = None
        for n in range(100000):
            candidate = f"qa-collection-{target}-{n}"
            event = policy.choose(source, candidate, 1)
            if event["source"][1] in (2, 3) and target in engine.select(event["source"][3], candidate+":1", "country01")["reward"]:
                seed = candidate
                break
        assert seed is not None, target
        tokens = iter((token_hex(16), token_hex(16), seed, seed))
        def random_token(n):
            return next(tokens, None) or token_hex(n)
        mode = "simple" if repeats % 2 == 0 else "full"
        modes.add(mode)
        for step in range(15):
            operation += 1
            params = dict(claim, expectedStep=step, operationId=f"{operation:032x}", autoMode=mode)
            limits = service._possession_limits(state.load(pid))
            limits["character"] = dict(result=len(state.load(pid)["characters"]))
            with patch("app.business.story_quest.token_hex", side_effect=random_token), patch.object(service, "_possession_limits", return_value=limits):
                response = call("quest/executeQuestEx", params)
            if step == 0:
                assert target in response["rewardInfo"]
                if target.startswith("item01"):
                    assert response["toInbox"]["reward"][target] > 0
                    result["characterOverflowToInbox"] = True
            before = state.load(pid)
            replay = call("quest/executeQuestEx", params)
            assert {k:v for k,v in replay.items() if k != "now"} == {k:v for k,v in response.items() if k != "now"}
            assert state.load(pid) == before
            run = StoryQuest.current(before)
            if StoryQuest.status(run) == "pending_battle":
                pending_operation = operation + 1
                operation = pending_operation
                pending = dict(claim, expectedStep=step+1, operationId=f"{operation:032x}", autoMode=mode)
                before_points = state.load(pid)["actionPoints"]
                assert call("quest/executeQuestEx", pending)["eventInfo"]["eventType"] in (6, 7)
                assert state.load(pid)["actionPoints"] == before_points
                bp = dict(battleInformation=dict(battleType="QUEST_BATTLE", questType="story",
                    encountId=run["encounterId"], deckIndex=dict(attacker=0, defender=0)))
                feed = call("battle/executeBattle", bp)
                assert feed["log"]["winner"] == "attacker"
                assert feed["result"]["payment"].get("item11_0000501", 0) > 0
                # Boss group C chooses skill EXP OR a skill jewel. Never turn
                # alternatives from the original row into simultaneous grants.
                skill_payments += int(feed["result"]["payment"].get(SKILL_EXP, 0) > 0)
                receipts = state.load(pid)[KEY]["encounterRecords"][str(run["encounterId"])]["battle"]["rewardReceipts"]
                assert state.load(pid)["entity"]["exp"] - before["entity"]["exp"] == sum(
                    r["reward"].get("item11_0000501", 0)-r["toInbox"].get("item11_0000501", 0) for r in receipts)
                before = state.load(pid)
                assert call("battle/executeBattle", bp) == feed
                assert state.load(pid) == before
                assert SKILL_EXP not in before["items"]
                payments += 1
        complete = call("quest/checkCompleteQuestEx", claim)
        assert complete["reward"]["area"] and not complete["reward"]["chapter"] and not complete["reward"]["quest"]
        repeats += 1
    saved = state.load(pid)
    assert all(t in StoryQuest.found_items(saved, 1, 1) for t in targets)
    collection = saved[LEDGER]["collection:1:1:1"]
    assert collection["issued"]
    assert saved["characters"][key]["skills"]["0"]["exp"] > 0 or saved["characters"][key]["skills"]["0"]["level"] > 1
    view = call("quest/getChapterData", claim)["area1"]
    assert all(view[f"item{i}"]["open"] == 1 for i in range(1, 5))
    for mode in ("simple", "full"):
        with state.atomic(player_ids=(pid,)) as unit:
            unit.players[pid]["actionPoints"]["missionPoint"].update(point=0, confirmTime=2_000_000_000)
        before = state.load(pid)
        operation += 1
        call("quest/executeQuestEx", dict(claim, expectedStep=0, operationId=f"{operation:032x}", autoMode=mode), failure=True)
        assert state.load(pid) == before
    assert call("quest/getAutoStep", {})["autoEnabled"] is True
    assert skill_payments > 0
    result.update(collectionFourOfFour=True, collectionIssuances=1, repeatRuns=repeats,
                  paymentReplaysVerified=payments, skillGrowthVerified=True, autoModes=sorted(modes),
                  battlesWithSkillExp=skill_payments,
                  autoStops=["encounter", "terminal", "insufficient-points"], localAutomaticPotionUse=False)
    cross_mode_reads(catalog, service, call, pid, result)


def live_check(catalog, profiles, backup_root, resume_checkpoint=None):
    return chain_check(catalog, profiles, backup_root, additional=additional, resume_checkpoint=resume_checkpoint)
