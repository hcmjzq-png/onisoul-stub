"""Stage 2.1 production catalogue/client contracts and optional existing-local-DB RPC preflight.

Never starts an instance or installs runtime code. --live-local first snapshots
the existing database privately, uses a dedicated QA account, and removes only
that account on success/failure. No cloud connection is supported.
"""
from __future__ import annotations

import argparse
import base64
from collections import Counter
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import threading
from contextlib import contextmanager
from random import Random
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.business.gameplay import GameplayService
from app.business.story_policy import StoryPolicy
from app.business.story_quest import KEY, QUEST, StoryQuest
from app.business.story_rewards import digest
from app.tables import TableCatalog


@contextmanager
def local_connections():
    """Bound QA connection churn without changing transaction/CAS semantics.

    The existing Windows MySQL can time out under thousands of short sockets.
    One connection per preflight thread is borrowed only inside this process.
    """
    from app import db
    original, local, connections = db._connect, threading.local(), []
    class Borrowed:
        def __init__(self, connection):
            self.connection = connection
        def __getattr__(self, name):
            return getattr(self.connection, name)
        def close(self):
            pass
    def borrow(*, select_database=True):
        assert select_database
        if not hasattr(local, "connection"):
            local.connection = original(select_database=True)
            connections.append(local.connection)
        return Borrowed(local.connection)
    try:
        with patch("app.db._connect", side_effect=borrow):
            yield
    finally:
        for connection in connections:
            connection.close()


def table_check(catalog: TableCatalog) -> dict:
    policy = StoryPolicy(GameplayService(catalog=catalog))
    areas, counts, monsters, rewards = [], Counter(), set(), set()
    for chapter in (1, 2):
        for area in range(1, 11):
            layout = policy.layout(chapter, area)
            areas.append(dict(chapter=chapter, area=area, steps=layout["steps"], sections=len(layout["sections"])))
            for section in layout["sections"]:
                for _, event in policy.candidates(section):
                    counts[event[1]] += 1
                    if event[1] in (6, 7):
                        monsters.add(event[3])
                        rewards.update(x for x in event[4:] if x != "none")
                    if event[1] in (2, 3):
                        rewards.add(event[3])
                for key in ("firstClearReward", "clearReward"):
                    if section.get(key) not in (None, "", "none"):
                        rewards.add(section[key])
    reward_table = catalog.load(QUEST+"_reward")
    for key in rewards:
        assert key in reward_table, key
    for key in monsters:
        row = catalog.load("monster_story_1")[key]
        assert row["maxHp"] > 0 and row["images"] and row["name"] in catalog.load("monsterMessage.json")
    for name in ("item01", "item08", "item11", "character", "item01Message.json", "country_setting",
                 "commonEffect", "playerLevel", "raidBoss", "raidBossEncount", "raidBossLevel", "skill", "skillMessage.json", "tactics"):
        catalog.load(name)
    return dict(areas=areas, totalSteps=sum(a["steps"] for a in areas), sections=sum(a["sections"] for a in areas),
                eventSourceCounts=dict(counts), monsters=len(monsters), referencedRewards=len(rewards),
                loadedTables=len(catalog._cache), manifestBypassed=False)


def client_check(root: Path) -> dict:
    checks = {
        "WebApiClient": ["executeQuestEx", "checkCompleteQuestEx", "getQuestProgress", "getChapterData", "getQuestCompleteFlags",
            "getQuestRewardOpenFlags", "openQuest", "getQuestEncount", "getQuestBossPunish", "QUEST_BATTLE", "encountId", "deckIndex"],
        "QuestDataCache": ["setQuestParameter", "cacheCompleteFlags", "cacheQuestRewardOpenFlags", "cacheChapterData"],
        "QuestScriptCommand": ["isBossRecover", "getBossEventParameter", "getQuestBossPunish", "processStepEvent", '"rewardInfo"',
            '"toInbox"', '"area"', '"chapter"', '"quest"', '"monsterId"', '"encountId"', '"step"', '"missionPoint"',
            "stepCount_ == 0", "Category.Boss", "Category.Enemy", "getPunishScriptName", "processQuestResult", "playItemGainResult"],
        "QuestStorySelector": ['"chapter"', "getCompleteFlags"],
        "QuestStoryAreaSelector": ['"maxStep"', '"step"', '"complete"'],
        "Script.Interpreter": ["evalFunctionCall", "res is IEnumerator", "while (e.MoveNext())"]}
    result = {}
    for name, tokens in checks.items():
        path = root/(name+".decompiled.cs")
        text = path.read_text(encoding="utf-8-sig")
        missing = [token for token in tokens if token not in text]
        assert not missing, (name, missing)
        result[name] = dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(), checkedTokens=len(tokens))
    return result


def live_check(catalog: TableCatalog, profiles: Path, backup_root: Path, *, additional=None, resume_checkpoint=None) -> dict:
    settings = json.loads(profiles.read_text(encoding="utf-8-sig"))
    # Fixed loopback-only existing instance; never take a host from profiles.
    os.environ.update(ONI_DB_HOST="127.0.0.1", ONI_DB_PORT="3307", ONI_DB_NAME="onisoul_local_test",
        ONI_DB_USER="oni_local_test", ONI_DB_PASSWORD=settings["mysql_app_password"], ONI_ENVIRONMENT="local-test",
        ONI_INSTANCE_ID="story21-preflight", ONI_BUILD_ID="story21-preflight")
    from app import db, state, paths
    paths.PC_BUNDLE_DIR = str(catalog.table_dir.parent/"bundles")
    from app.main import build_registry
    from app.protocol.envelope import parse_params

    backup = backup_root/("story-stage21-"+datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid4().hex[:8]+".json")
    backup.parent.mkdir(parents=True, exist_ok=True)
    snapshot = {}
    with db.connection() as connection, connection.cursor() as cursor:
        cursor.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
        cursor.execute("SHOW TABLES")
        for row in cursor.fetchall():
            table = next(iter(row.values()))
            if not re.fullmatch(r"[A-Za-z0-9_]+", table):
                raise ValueError("unsafe backup table name")
            cursor.execute(f"SHOW CREATE TABLE `{table}`")
            schema = cursor.fetchone()
            cursor.execute(f"SELECT * FROM `{table}`")
            snapshot[table] = dict(schema=schema, rows=cursor.fetchall())
    def encode(value):
        if isinstance(value, bytes):
            return {"base64": base64.b64encode(value).decode("ascii")}
        raise TypeError(type(value).__name__)
    backup.write_text(json.dumps(snapshot, ensure_ascii=False, default=encode), encoding="utf-8")
    assert backup.stat().st_size > 0  # completed snapshot BEFORE first DB write
    service = GameplayService(catalog=catalog)
    with patch("app.main.GameplayService", return_value=service):
        registry = build_registry()
    call_count, session = 0, None
    def call(api, params, *, owner=None, failure=False):
        nonlocal call_count
        # Same form params envelope/Registry as the installed local protocol,
        # without creating a second server, listener, or client copy.
        params = parse_params(urlencode(dict(params=json.dumps(params))).encode(), "application/x-www-form-urlencoded")
        code, body = registry.dispatch(api, params, owner or session)
        call_count += 1
        assert code == 200, (api, code, body)
        assert bool(body.get("errorReason") or body.get("succeeded") is False) == failure, (api, body)
        return body
    legacy_evidence = []
    for row in snapshot.get("players", {}).get("rows", []):
        player = json.loads(row["state_json"])
        if not player.get("patrolStoryV1"):
            continue
        pid = row["player_id"]
        before = state.load(pid)
        views = [call("quest/getChapterData", dict(questType="story", questId=1, chapterId=c), owner=dict(playerId=pid)) for c in (1, 2)]
        legacy_evidence.append(dict(legacyAreas={k: {f: r.get(f) for f in ("step", "complete")}
            for k, r in player["patrolStoryV1"]["areas"].items() if r.get("step") or r.get("complete")},
            debugFrontPresent=bool(player.get("localQuestDebugFrontV1")), realFirstClear=bool(player.get(KEY, {}).get("firstClear")),
            projectedAreas={f"{c}_{a}": {f: views[c-1][f"area{a}"][f] for f in ("step", "complete")}
                for c in (1, 2) for a in range(1, 11)}))
        assert state.load(pid) == before, "owner save changed during read"

    account = "story-stage21-qa-"+uuid4().hex
    session, _ = service._issue_login(account)
    pid = session["playerId"]
    result = dict(backupSha256=hashlib.sha256(backup.read_bytes()).hexdigest(), snapshotTables=len(snapshot),
                  legacyEvidence=legacy_evidence, realDatabase=True, newInstance=False)
    operation, event_counts, states_seen, battles = 0, Counter(), set(), 0
    def execute(c=1, a=1, **extra):
        nonlocal operation
        operation += 1
        run = StoryQuest.area_run(state.load(pid), c, a)
        return call("quest/executeQuestEx", dict(questType="story", questId=1, chapterId=c, areaId=a,
            expectedStep=run["step"] if run else 0, operationId=f"{operation:032x}", **extra))
    try:
        call("auth/createPlayer", dict(username="S21QA"+uuid4().hex[:10], countryId="country01", navigatorId="navi8000101", colorIndex="color1"))
        if resume_checkpoint is not None:
            checkpoint = json.loads(resume_checkpoint.read_text(encoding="utf-8"))
            assert checkpoint["kind"] == "story-stage22-disposable-qa"
            with state.atomic(player_ids=(pid,)) as unit:
                qa = deepcopy(checkpoint["qaState"])
                qa["entity"]["playerId"] = pid
                qa["_revision"] = unit.players[pid]["_revision"]
                unit.players[pid].clear()
                unit.players[pid].update(qa)
            result.update(checkpoint["chainEvidence"], resumedDisposableQa=True)
            additional(catalog, service, call, pid, result)
            result["additionalRpcCalls"] = call_count
            return result
        with state.atomic(player_ids=(pid,)) as unit:
            p = unit.players[pid]
            p["missions"]["12"] = "A"
            p["actionPoints"]["missionPoint"].update(point=5000, maxPoint=5000, confirmTime=0)
            for char in p["characters"].values():
                char.update(atk=3000, **{"def": 3000, "int": 3000}, skills={})
        call("quest/openQuest", dict(questType="story"))
        # Exercise both genuine defeat paths before any completion is issued.
        for lose_kind in (6, 7):
            for _ in range(15):
                payload = execute()
                run = StoryQuest.current(state.load(pid))
                kind = run["event"]["source"][1]
                if kind not in (6, 7):
                    continue
                battle_params = dict(battleInformation=dict(battleType="QUEST_BATTLE", questType="story",
                    encountId=run["encounterId"], deckIndex=dict(attacker=0, defender=0)))
                if kind == lose_kind:
                    with state.atomic(player_ids=(pid,)) as unit:
                        for char in unit.players[pid]["characters"].values():
                            char.update(atk=1, **{"def": 1, "int": 1}, skills={})
                feed = call("battle/executeBattle", battle_params)
                if kind == lose_kind:
                    assert feed["log"]["winner"] == "defender"
                    states_seen.add("defeated")
                    session, _ = service._issue_login(account)
                    assert call("quest/getQuestProgress", {})["story"]["current"]["step"] == 0
                    assert "story" not in call("quest/getQuestEncount", {})
                    call("quest/checkCompleteQuestEx", dict(questType="story", questId=1, chapterId=1, areaId=1), failure=True)
                    old = run["encounterId"]
                    with state.atomic(player_ids=(pid,)) as unit:
                        for char in unit.players[pid]["characters"].values():
                            char.update(atk=3000, **{"def": 3000, "int": 3000}, skills={})
                    # New run then immutable old feed; subsequent loop continues
                    # this run, so no paid click is hidden by the test harness.
                    before = state.load(pid)
                    assert call("battle/executeBattle", battle_params) == feed
                    assert state.load(pid) == before
                    break
            else:
                raise AssertionError(f"no source event {lose_kind} encountered for defeat")
        # The two loss trials leave the area at its real starting point.
        for c in (1, 2):
            for a in range(1, 11):
                for step in range(15):
                    payload = execute(c, a)
                    assert payload["executeInfo"]["step"] == step+1
                    run = StoryQuest.current(state.load(pid))
                    kind = run["event"]["source"][1]
                    event_counts[kind] += 1
                    states_seen.add(StoryQuest.status(run))
                    session, _ = service._issue_login(account)  # real DB session renewal
                    position = call("quest/getQuestProgress", {})["story"]["current"]
                    assert (position["chapter"], position["area"], position["step"]) == (c, a, step+1)
                    if kind in (6, 7):
                        pending = call("quest/getQuestEncount", {})["story"]
                        assert pending["step"] == step+1
                        call("quest/getQuestBossPunish", dict(questType="story", questId=1, chapterId=c, areaId=a))
                        before = state.load(pid)
                        operation += 1
                        retry_params = dict(questType="story", questId=1, chapterId=c, areaId=a,
                            expectedStep=step+1, operationId=f"{operation:032x}")
                        if kind == 6 and "parallelPending" not in result:
                            with ThreadPoolExecutor(max_workers=4) as pool:
                                recovered_many = list(pool.map(lambda _: call("quest/executeQuestEx", retry_params), range(8)))
                            recovered = recovered_many[0]
                            assert all(r == recovered for r in recovered_many)
                            result["parallelPending"] = 8
                        else:
                            recovered = call("quest/executeQuestEx", retry_params)
                        assert recovered["eventInfo"] == payload["eventInfo"]
                        assert state.load(pid)["actionPoints"] == before["actionPoints"]
                        params = dict(battleInformation=dict(battleType="QUEST_BATTLE", questType="story",
                            encountId=run["encounterId"], deckIndex=dict(attacker=0, defender=0)))
                        feed = call("battle/executeBattle", params)
                        assert feed["log"]["winner"] == "attacker"
                        replay = call("battle/executeBattle", params)
                        assert replay == feed
                        battles += 1
                        states_seen.add(StoryQuest.status(StoryQuest.current(state.load(pid))))
                claim_params = dict(questType="story", questId=1, chapterId=c, areaId=a)
                session, _ = service._issue_login(account)
                assert "story" not in call("quest/getQuestEncount", {})
                call("quest/getQuestBossPunish", claim_params)
                claim = call("quest/checkCompleteQuestEx", claim_params)
                assert bool(claim["reward"]["area"])
                assert bool(claim["reward"]["chapter"]) == (a == 10)
                assert not claim["reward"]["quest"]
                assert call("quest/checkCompleteQuestEx", claim_params)["reward"] == dict(area={}, chapter={}, quest={})
                states_seen.add("completed")
                print(f"verified story/1/{c}/{a}", flush=True)
            assert call("quest/getQuestCompleteFlags", dict(questType="story"))[QUEST][f"chapter{c}"] == 1
        saved = state.load(pid)[KEY]
        assert len(saved["completions"]) == 20
        assert call("quest/getQuestRewardOpenFlags", dict(questType="story", questId=1))["chapter1"] is True
        assert call("quest/getQuestRewardOpenFlags", dict(questType="story", questId=1))["chapter2"] is True
        mode_errors = {}
        for mode in ("RAIDBOSS_BATTLE", "VS_BATTLE", "GIGANTIC_RAIDBOSS_BATTLE"):
            before = state.load(pid)[KEY]
            body = call("battle/executeBattle", dict(battleInformation=dict(battleType=mode, questType="story",
                encountId=2_000_001, isTurfWar=False, deckIndex=dict(attacker=0, defender=0))), failure=True)
            assert state.load(pid)[KEY] == before
            mode_errors[mode] = body["errorReason"]
        result.update(rpcCalls=call_count, completedAreas=20, paidSteps=300, battles=battles, sourceEventCounts=dict(event_counts),
                      recoveryStates=sorted(states_seen), receiptCount=len(saved["operations"]), firstClearGold=saved["firstClear"]["goldDelta"],
                      crossModeRejections=mode_errors)
        if additional is not None:
            checkpoint = backup.with_name(backup.stem+"-qa-checkpoint.json")
            checkpoint.write_text(json.dumps(dict(kind="story-stage22-disposable-qa", qaState=state.load(pid),
                chainEvidence={k:result[k] for k in ("rpcCalls", "completedAreas", "paidSteps", "battles",
                    "sourceEventCounts", "recoveryStates", "receiptCount", "firstClearGold", "crossModeRejections")})), encoding="utf-8")
            additional(catalog, service, call, pid, result)
        result["rpcCalls"] = call_count
    finally:
        # Preserve every pre-existing row, including concurrent owner activity.
        with db.connection() as connection, connection.cursor() as cursor:
            cursor.execute("DELETE FROM players WHERE player_id=%s", (pid,))
            cursor.execute("DELETE FROM sessions WHERE account_key=%s", (account,))
            cursor.execute("DELETE FROM accounts WHERE account_key=%s", (account,))
        result["qaRowsRemoved"] = True
    return result


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--tables", required=True, type=Path)
    p.add_argument("--client-source", required=True, type=Path)
    p.add_argument("--report", required=True, type=Path)
    p.add_argument("--live-local", action="store_true")
    p.add_argument("--confirm-live-local", action="store_true", help="explicitly authorize writes after the private backup")
    p.add_argument("--profiles", type=Path)
    p.add_argument("--backup-dir", type=Path)
    args = p.parse_args()
    live = args.live_local and args.confirm_live_local
    if args.confirm_live_local and not args.live_local:
        p.error("--confirm-live-local requires --live-local")
    if live and not (args.profiles and args.backup_dir):
        p.error("--live-local requires private --profiles and --backup-dir")
    catalog = TableCatalog(args.tables)
    report = dict(tables=table_check(catalog), client=client_check(args.client_source))
    report["dryRun"] = not live
    if live:
        rng = Random("story-stage21-preflight-v1")
        with local_connections(), patch("app.business.story_quest.token_hex", side_effect=lambda n: rng.getrandbits(n*8).to_bytes(n, "big").hex()):
            report["protocol"] = live_check(catalog, args.profiles, args.backup_dir)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(dict(areas=len(report["tables"]["areas"]), sections=report["tables"]["sections"],
        monsters=report["tables"]["monsters"], sourceFiles=len(report["client"]), live=live, dryRun=not live), ensure_ascii=False))


if __name__ == "__main__":
    main()
