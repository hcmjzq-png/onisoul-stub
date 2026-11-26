"""Read-only local-account replay audit. No listeners, runtime installs or DB writes.

Pass private paths via arguments. Only aggregate, anonymous output is public;
native wire roundtrip files stay under the requested private work directory.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from copy import deepcopy
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.business.gameplay import GameplayService
from app.business.story_combat import StoryCombat
from app.business.story_policy import StoryPolicy
from app.business.story_quest import KEY, StoryQuest
from app.business.story_rewards import digest
from app.main import build_registry
from app.protocol.legacy_msgpack import pack as pack_msgpack, unpack
from app.tables import TableCatalog
from tools.gameplay_smoke import MemoryState, MemorySessions

CASES = ((1, 1), (1, 10), (2, 1), (2, 9), (2, 10))


def pack_igbinary(feed: dict) -> bytes:
    """Validation-only subset of PC IgBinary.Unserializer tags, with strings interned.

    This is never installed as an HTTP codec. Native decoder evidence:
    Unserializer.cs readArray/readzval/unserialize; numbers must be PC doubles.
    """
    strings = {}

    def sized(number: int, tag: int) -> bytes:
        width = 1 if number <= 255 else 2 if number <= 65535 else 4
        return bytes((tag + {1: 0, 2: 1, 4: 2}[width],)) + number.to_bytes(width, "big")

    def encode(value: object, depth: int = 0) -> bytes:
        if depth > 64:
            raise ValueError("IgBinary nesting limit")
        if value is None:
            return b"\x00"
        if isinstance(value, bool):
            return b"\x05" if value else b"\x04"
        if isinstance(value, (int, float)):
            if not math.isfinite(value) or abs(value) > 2**53:
                raise ValueError("IgBinary number outside PC double range")
            return b"\x0c" + struct.pack(">d", value)
        if isinstance(value, str):
            if not value:
                return b"\x0d"
            if value in strings:
                return sized(strings[value], 14)
            strings[value] = len(strings)
            raw = value.encode("utf-8")
            return sized(len(raw), 17) + raw
        if isinstance(value, (list, tuple)):
            value = {str(i): item for i, item in enumerate(value)}
        if isinstance(value, dict):
            return sized(len(value), 20) + b"".join(
                encode(str(k), depth + 1) + encode(v, depth + 1) for k, v in value.items())
        raise ValueError("unsupported IgBinary value")

    return b"\x00\x00\x00\x02" + encode(feed)


def summarize(feed: dict) -> dict:
    process = list(feed["process"].values())
    record = feed["result"]["record"]
    return dict(winner=feed["log"]["winner"], members=len(feed["information"]["attacker"]["characters"]),
        monsterHp=feed["information"]["defender"]["maxHp"],
        turns=sum(e["event"] == "beginTurn" for e in process),
        attacks=sum(e["event"] == "playerAttack" for e in process),
        counters=sum(e["event"] == "monsterAction" for e in process),
        criticals=sum(e["event"] == "playerAttack" and e["value"]["critical"] for e in process),
        skillCount=feed["information"]["attacker"]["skillCount"],
        damage=feed["information"]["attacker"]["totalDamage"],
        maxAttack=record["maxAttack"]["value"],
        remainingHp=feed["information"]["attacker"]["hp"],
        jsonBytes=len(json.dumps(feed, ensure_ascii=False, separators=(",", ":")).encode()),
        msgpackBytes=len(pack_msgpack(feed)), igbinaryBytes=len(pack_igbinary(feed)))


def memory_registry(player: dict, catalog: TableCatalog):
    """Real registry/handlers with dependency-injected memory transactions only."""
    states = MemoryState()
    player = deepcopy(player)
    # Remove private identities before feeding the memory-only registry.
    player["entity"].update(playerId="story-replay-audit", username="audit")
    pid = player["entity"]["playerId"]
    states.save(player, pid)
    service = GameplayService(catalog=catalog, load_state=states.load, save_state=states.save, session_store=MemorySessions())

    @contextmanager
    def atomic(*, player_ids, **kwargs):
        if kwargs.get("shared_keys"):
            raise AssertionError("story audit must not use shared storage")
        unit = SimpleNamespace(players={p: states.load(p) for p in player_ids})
        yield unit
        for p, value in unit.players.items():
            states.save(value, p)

    story = StoryQuest(service, atomic=atomic, clock=lambda: 1800000000)
    with patch("app.main.GameplayService", return_value=service), patch("app.main.StoryQuest", return_value=story):
        registry = build_registry()
    return states, registry, story, dict(playerId=pid)


def registry_case(player: dict, catalog: TableCatalog, source: dict, config: dict,
                  chapter: int, area: int, kind: int, *, seed: str = "animation-audit") -> tuple[dict, bool]:
    states, registry, story, session = memory_registry(player, catalog)
    pid, encounter = session["playerId"], "10001"
    working = states.load(pid)
    # This is a settlement simulation: synthetic owned pending ledger, genuine
    # source monster, actual formation and actual handler. Exploration/rewards
    # are not being claimed as a full client campaign acceptance here.
    event = dict(source=[1, kind, "none", config["monsterId"], "none", "none", "none"])
    run = dict(runId="audit", chapter=chapter, area=area, step=15, status="pending_battle", schemaVersion=2,
        quest=1, encounterId=int(encounter), policyVersion="audit", paidSteps=[dict(eventEnded=False)],
        config=deepcopy(config), event=event, monster=source)
    working[KEY] = dict(runs={"audit": run}, encounters={encounter: "audit"}, currentRunId="audit",
        encounterRecords={encounter: dict(runId="audit", monster=source, config=config, seed=seed, event=event)})
    states.save(working, pid)
    params = dict(battleInformation=dict(battleType="QUEST_BATTLE", questType="story", encountId=int(encounter),
        deckIndex=dict(attacker=0, defender=0)))

    def call():
        status, result = registry.dispatch("battle/executeBattle", params, session)
        assert status == 200 and result.get("succeeded") is True, result.get("errorReason")
        return result

    feed = call()
    before = states.load(pid)
    assert call() == feed and states.load(pid) == before, "encounter replay changed the saved result"
    reset = story.current(before)["step"] == 0
    assert reset == (feed["log"]["winner"] == "defender")
    assert unpack(pack_msgpack(feed)) == feed
    return feed, reset


def audit(player: dict, catalog: TableCatalog, private_dir: Path) -> dict:
    original = player
    before = digest(player)
    player = deepcopy(player)
    player["entity"].update(playerId="story-replay-audit", username="audit")
    player.pop(KEY, None)
    config = json.loads((Path(__file__).resolve().parents[1]/"config/story-quest-stage21.json").read_text(encoding="utf-8"))
    service = GameplayService(catalog=catalog)
    engine, policy = StoryCombat(service), StoryPolicy(service)
    rows = catalog.load("monster_story_1")
    result = dict(databaseReadOnly=True, runtimeModified=False, ownerGuiOperated=False, clientUiTested=False, cases=[])
    private_dir.mkdir(parents=True, exist_ok=True)
    for team in ("real", "weak100"):
        squad = deepcopy(player)
        if team == "weak100":
            squad["decks"]["quest"]["0"].update(equip={}, tactics={})
            for card in squad["characters"].values():
                card.update(atk=100, **{"def": 100, "int": 100}, skills={})
        for chapter, area in CASES:
            layout = policy.layout(chapter, area)
            sources = {kind: next(e[3] for section in layout["sections"] for _, e in policy.candidates(section) if e[1] == kind)
                       for kind in (6, 7)}
            for kind, monster_id in sources.items():
                cfg = dict(config, monsterId=monster_id)
                feed = engine.resolve(squad, rows[monster_id], cfg, "animation-audit", 1800000000)
                assert engine.resolve(squad, rows[monster_id], cfg, "animation-audit", 1800000000) == feed
                assert (feed["log"]["winner"] == "attacker") == (team == "real")
                summary = summarize(feed)
                assert summary["members"] == 5 and summary["attacks"] > 0 and summary["maxAttack"] > 0
                assert summary["igbinaryBytes"] < 150000 and summary["msgpackBytes"] < 150000
                if team == "real":
                    assert summary["skillCount"] > 0
                protocol, reset = registry_case(squad, catalog, rows[monster_id], cfg, chapter, area, kind)
                summary.update(team=team, chapter=chapter, area=area, eventType=kind,
                    registryReplayReadOnly=True, defeatReset=reset)
                result["cases"].append(summary)
                (private_dir/f"{team}-{chapter}-{area}-{kind}.igb").write_bytes(pack_igbinary(protocol))
                # Private expected JSON is only compared locally, never published.
                (private_dir/f"{team}-{chapter}-{area}-{kind}.expected.json").write_text(json.dumps(protocol, ensure_ascii=False), encoding="utf-8")
    # The high-roll primary seed legitimately one-shots even the last Boss.
    # Exercise a separate, disclosed lower-roll encounter for actual counters;
    # never insert retaliation after a dead monster just to satisfy a metric.
    cfg = dict(config, monsterId="q_boss_0001_20")
    counter, _ = registry_case(player, catalog, rows[cfg["monsterId"]], cfg, 2, 10, 7, seed="no-critical-first")
    result["counterSample"] = dict(summarize(counter), team="real", chapter=2, area=10, eventType=7,
                                   seed="no-critical-first", registryReplayReadOnly=True)
    assert result["counterSample"]["counters"] > 0 and counter["log"]["winner"] == "attacker"
    (private_dir/"counter-real-2-10-7.igb").write_bytes(pack_igbinary(counter))
    (private_dir/"counter-real-2-10-7.expected.json").write_text(json.dumps(counter, ensure_ascii=False), encoding="utf-8")
    assert digest(original) == before, "audit mutated its input account"
    result["inputDigestUnchanged"] = True
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("tables", "profiles", "private-dir", "client-source", "report"):
        parser.add_argument("--"+name, required=True, type=Path)
    args = parser.parse_args()
    import pymysql
    settings = json.loads(args.profiles.read_text(encoding="utf-8-sig"))
    connection = pymysql.connect(host="127.0.0.1", port=3307, user="oni_local_test",
        password=settings["mysql_app_password"], database="onisoul_local_test")
    try:
        with connection.cursor() as cursor:
            cursor.execute("START TRANSACTION READ ONLY")
            cursor.execute("""SELECT JSON_OBJECT(
                'entity', JSON_EXTRACT(state_json, '$.entity'),
                'decks', JSON_EXTRACT(state_json, '$.decks'),
                'characters', JSON_EXTRACT(state_json, '$.characters'),
                'equips', JSON_EXTRACT(state_json, '$.equips'),
                'tactics', JSON_EXTRACT(state_json, '$.tactics'),
                'missions', JSON_EXTRACT(state_json, '$.missions'))
                FROM players WHERE JSON_EXTRACT(state_json, '$.storyQuestMvpV1.firstClear') IS NOT NULL""")
            players = [json.loads(row[0]) for row in cursor.fetchall()]
            if len(players) != 1:
                raise ValueError("expected one local test account with trusted story history")
            before = digest(players[0])
            result = audit(players[0], TableCatalog(args.tables), args.private_dir)
            assert digest(players[0]) == before
        connection.rollback()
    finally:
        connection.close()
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(Path(__file__).with_name("check_story_igbinary.ps1")),
                    "-ClientSource", str(args.client_source), "-InputDirectory", str(args.private_dir)], check=True)
    for path in args.private_dir.glob("*.igb"):
        assert json.loads(path.with_suffix(".expected.json").read_text(encoding="utf-8")) == json.loads(
            Path(str(path)+".json").read_text(encoding="utf-8-sig")), "native IgBinary roundtrip changed battle"
    result.update(originalIgBinaryDecoder=True, ownerStateUnchanged=True)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
