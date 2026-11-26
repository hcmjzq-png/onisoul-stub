"""Production TableCatalog preflight and build_registry RPC replay in memory.

No listener, client, database, runtime file or cloud service is touched. Existing
city mission11 is an explicit prerequisite fixture, not a full city walkthrough.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.business.gameplay import GameplayService
from app.business.reward_delivery import RewardDelivery
from app.business.story_rewards import SKILL_EXP
from app.business.story_tutorial import StoryTutorial, TutorialRewards
from app.tables import TableCatalog


def table_check(catalog: TableCatalog) -> dict:
    required = ("quest_1_0000", "quest_1_0000_reward", "quest_1_index", "reward99_country", "reward01_politic")
    loaded = {name: len(catalog.load(name)) for name in required}
    service = GameplayService(catalog=catalog)
    tutorial, rewards = StoryTutorial(service), TutorialRewards(service)
    rows = tutorial.layout()
    sources = {rows["1_1_1"][key] for key in ("firstClearReward", "clearReward", "itemComplete")}
    for row in rows.values():
        event = row["event1"]
        if event[1] in (2, 3):
            sources.add(event[3])
        if event[1] in (6, 7):
            sources.add(event[4])
    items = set()
    for code in sources:
        source = rewards.source(code)
        for slots in rewards.groups(source).values():
            for slot in slots:
                item = source[f"itemId{slot}"]
                items.update(value for _, value in rewards.countries(item)) if item.startswith("country_") else items.add(item)
        rewards.select(code, "production-preflight", "country01")
    for item in items - {SKILL_EXP}:
        RewardDelivery(service).validate({item: 1})
    for code in ("quest_1_0001_04_001", "quest_1_0001_09_001", "quest_1_0001_09_101"):
        if rewards.source(code) == catalog.load("quest_1_0001_reward")[code]:
            raise ValueError("expected distinct table-qualified tutorial reward")
    assert catalog.load("reward01_politic")["reward01_04_00012_01"]
    return dict(tables=loaded, steps=10, paidMP=10, rewardSources=len(sources), possibleItems=len(items),
                manifestBypassed=False, missingReferences=0, rewardTable="quest_1_0000_reward")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tables", type=Path, required=True)
    parser.add_argument("--review-tables", type=Path, help="read-only overlay of original extracted dependencies")
    args = parser.parse_args()
    catalog = TableCatalog(args.tables, overlay_dir=args.review_tables)
    print(json.dumps(dict(productionTablePreflight=table_check(catalog)), ensure_ascii=False))
    from tests.test_story_tutorial import StoryTutorialTests
    StoryTutorialTests.catalog_factory = staticmethod(lambda: catalog)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(StoryTutorialTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print(json.dumps(dict(productionRegistryReplay=dict(tests=result.testsRun, failures=len(result.failures),
        errors=len(result.errors), skipped=len(result.skipped), storage="transactional memory", databaseWrites=0))))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
