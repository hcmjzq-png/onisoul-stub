"""Read-only local story squad audit; publish aggregates, never account/roster IDs."""
from __future__ import annotations
import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.business.gameplay import GameplayService
from app.business.story_combat import StoryCombat
from app.business.story_quest import KEY
from app.business.story_rewards import digest
from app.tables import TableCatalog

CASES = ((1, 1), (1, 10), (2, 1), (2, 9), (2, 10))


def audit(player: dict, catalog: TableCatalog, config: dict) -> dict:
    before = digest(player)
    ids = [str(int(value)) for value in player["decks"]["quest"]["0"]["ids"].values() if value != "empty"]
    totals = {stat: sum(player["characters"][cid][stat] for cid in ids) for stat in ("atk", "def", "int")}
    result = dict(teamSummary=dict(members=len(ids), baseTotals=totals), cases=[], databaseReadOnly=True)
    combat = StoryCombat(GameplayService(catalog=catalog))
    for kind in ("real", "weak100"):
        squad = deepcopy(player)
        if kind == "weak100":
            squad["decks"]["quest"]["0"].update(equip={}, tactics={})
            for cid in ids: squad["characters"][cid].update(atk=100, **{"def": 100, "int": 100}, skills={})
        for chapter, area in CASES:
            monster = f"q_boss_0001_{(chapter-1)*10+area:02}"
            feed = combat.resolve(squad, catalog.load("monster_story_1")[monster], dict(config, monsterId=monster),
                                  "stage21-review-balance", 1800000000)
            result["cases"].append(dict(team=kind, chapter=chapter, area=area, monsterHp=feed["information"]["defender"]["maxHp"],
                winner=feed["log"]["winner"], turns=sum(e["event"] == "beginTurn" for e in feed["process"].values()),
                counters=sum(e["event"] == "monsterAction" for e in feed["process"].values()),
                remainingHp=feed["information"]["attacker"]["hp"], maxHp=feed["information"]["attacker"]["maxHp"]))
    assert digest(player) == before
    result.update(configDigest=digest(config), playerUnchanged=True)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("tables", "profiles", "report"): p.add_argument("--"+name, type=Path, required=True)
    p.add_argument("--player-id", help="private selector when several real accounts have MVP history")
    args = p.parse_args()
    import pymysql
    settings = json.loads(args.profiles.read_text(encoding="utf-8-sig"))
    connection = pymysql.connect(host="127.0.0.1", port=3307, user="oni_local_test",
        password=settings["mysql_app_password"], database="onisoul_local_test")
    try:
        with connection.cursor() as cursor:
            cursor.execute("START TRANSACTION READ ONLY")
            cursor.execute("SELECT player_id,state_json FROM players")
            players = [json.loads(raw) for pid, raw in cursor.fetchall() if args.player_id is None or args.player_id == pid]
        owners = [player for player in players if player.get(KEY, {}).get("firstClear")]
        if len(owners) != 1: raise ValueError("select one local account with --player-id; no state was written")
        config = json.loads((Path(__file__).resolve().parents[1]/"config/story-quest-stage21.json").read_text(encoding="utf-8"))
        report = audit(owners[0], TableCatalog(args.tables), config)
        connection.rollback()
    finally:
        connection.close()
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__": main()
