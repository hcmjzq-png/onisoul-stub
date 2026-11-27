"""Nine real pools and owned, atomic key/free opening including 100-way retries."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app.business.random_quest_data import RandomQuestData, original_data
from app.business.story_combat import StoryCombat
from app.business.treasure_box import KEY, box_key
from tests.test_audit_batch1_errors_missions import assert_failure, failure_message
from tests.test_random_quest import PARAMS, RandomHarness


class TreasureDataTests(unittest.TestCase):
    def test_nine_pools_every_original_slot_and_sha256(self):
        data = original_data()
        root = Path(__file__).parents[1] / "app/business/random_quest_data"
        expected_slots = {"bronze": 10, "silver": 8, "gold": 9}
        for metal, slots in expected_slots.items():
            for number in range(1, 4):
                row = data.reward(f"reward11_{metal}_{number:03}")
                self.assertEqual(row["id"], f"reward11_{metal}_{number:03}")
                for slot in range(1, 11):
                    keys = [f"group{slot}", f"ratio{slot}min", f"ratio{slot}max", f"itemId{slot}", f"count{slot}min", f"count{slot}max"]
                    self.assertTrue(all(k in row for k in keys))
                    if slot <= slots:
                        self.assertEqual(row[f"group{slot}"], "A")
                        self.assertGreater(row[f"ratio{slot}min"], 0)
                        self.assertEqual(row[f"ratio{slot}min"], row[f"ratio{slot}max"])
                        self.assertGreater(row[f"count{slot}min"], 0)
                        self.assertEqual(row[f"count{slot}min"], row[f"count{slot}max"])
                    else:
                        self.assertTrue(all(row[k] == "" for k in keys))
        proof = data.manifest["tables"]["reward11_treasurebox.json"]
        self.assertEqual(proof["sha256"], proof["sourceSha256"])
        for filename, proof in data.manifest["tables"].items():
            self.assertEqual(hashlib.sha256((root / filename).read_bytes()).hexdigest(), proof["sha256"])

    def test_modified_pool_rejected_before_gameplay(self):
        original = Path(__file__).parents[1] / "app/business/random_quest_data"
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for path in original.glob("*.json"):
                shutil.copyfile(path, root / path.name)
            path = root / "reward11_treasurebox.json"
            path.write_bytes(path.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "SHA256"):
                RandomQuestData(root)


class TreasureTests(RandomHarness):
    def create_box(self, *, metal="bronze", pool=1, step=0):
        event = next(e for e in self.data.events(self.data.section(1, 0)) if e[1] == 9 and metal in e[3])
        event = deepcopy(event)
        event[3] = f"reward11_{metal}_{pool:03}"
        with patch.object(self.random, "choose", return_value=event):
            body = self.okay(self.step(step))
        return body["eventInfo"]["treasureInfo"]

    def open(self, box, use=None, session=True):
        return self.query("openTreasureBox", dict(treasureId=box["treasureId"], useItem=use or {}), session=session)

    def seed_for(self, box, *, opened=None, item=None):
        from random import Random
        for i in range(10000):
            seed = str(i)
            row = self.random.current(self.saved())["treasure"]
            event = row["payload"]
            if opened is not None and (Random(seed + ":open").randrange(100) < event[4]) != opened:
                continue
            selected = self.random.boxes.rewards.select(event[3], seed, self.saved()["entity"]["country"])
            if item and item not in selected["reward"]:
                continue
            self.update(lambda p: p[KEY]["runs"]["1"]["treasure"].update(seed=seed))
            return selected["reward"]
        self.fail("could not find deterministic original reward seed")

    def test_trusted_seven_field_instance_and_native_response_shape(self):
        box = self.create_box()
        run = self.random.current(self.saved())
        trusted = run["treasure"]
        self.assertEqual(len(trusted["payload"]), 7)
        self.assertEqual((trusted["owner"], trusted["runId"], trusted["step"]), (self.pid, run["runId"], 1))
        self.assertEqual(set(box), {"treasureId", "rewardId", "keyItemId", "keyItemCount", "haveCount"})
        before = self.saved()
        pending = self.okay(self.step(1))
        self.assertEqual(pending["eventInfo"]["treasureInfo"], box)
        self.assertEqual(self.saved(), before)

    def test_key_open_each_metal_consumes_exact_original_key_and_grants(self):
        for i, metal in enumerate(("bronze", "silver", "gold")):
            box = self.create_box(metal=metal, step=i)
            key = box["keyItemId"]
            self.update(lambda p: p.setdefault("items", {}).update({key: 2}))
            body = self.okay(self.open(box, {key: 1}))
            self.assertIs(body["open"], True)
            self.assertTrue(body["reward"])
            self.assertEqual(body["item"], {self.data.tables["item07"][key]["parameterId"]: 1})
            self.assertEqual(self.saved()["items"][key], 1)
            self.assertIn(box_key(self.pid, int(box["treasureId"])), self.records)
            self.assertEqual(self.random.current(self.saved())["status"], "in_progress")

    def test_keyless_success_and_failed_attempt_both_consume_encounter_once(self):
        for i, succeeds in enumerate((True, False)):
            box = self.create_box(step=i)
            self.seed_for(box, opened=succeeds, item="item07_0070001" if succeeds else None)
            before = self.saved()
            body = self.okay(self.open(box))
            self.assertIs(body["open"], succeeds)
            self.assertEqual(bool(body["reward"]), succeeds)
            self.assertEqual(body["item"], {})
            after = self.saved()
            self.assertEqual(after["actionPoints"], before["actionPoints"])
            self.assertEqual(self.okay(self.open(box))["reward"], body["reward"])
            self.assertEqual(self.saved(), after)
            self.assertNotIn("treasure", self.random.current(after))
            assert_failure(self, self.open(box, {box["keyItemId"]: 1}))

    def test_100_concurrent_key_opens_charge_one_key_and_reward_once(self):
        box = self.create_box()
        key = box["keyItemId"]
        self.update(lambda p: p.setdefault("items", {}).update({key: 100}))
        reward = self.seed_for(box, item="item07_0070001")
        before = self.saved()["items"].get("item07_0070001", 0)
        with ThreadPoolExecutor(max_workers=12) as pool:
            replies = list(pool.map(lambda _: self.open(box, {key: 1}), range(100)))
        for body in replies:
            self.assertIs(self.okay(body)["open"], True)
            self.assertEqual(body["reward"], reward)
        self.assertEqual(self.saved()["items"][key], 99)
        self.assertEqual(self.saved()["items"]["item07_0070001"], before + reward["item07_0070001"])
        self.assertEqual(len([k for k in self.records if k[0] == "random-quest-treasure-v1"]), 1)

    def test_100_concurrent_keyless_opens_roll_only_once(self):
        box = self.create_box()
        reward = self.seed_for(box, opened=True, item="item07_0070001")
        before = self.saved()["items"].get("item07_0070001", 0)
        with ThreadPoolExecutor(max_workers=12) as pool:
            replies = list(pool.map(lambda _: self.open(box), range(100)))
        self.assertTrue(all(b["open"] for b in replies))
        self.assertEqual(self.saved()["items"]["item07_0070001"], before + reward["item07_0070001"])

    def test_insufficient_wrong_key_count_and_forged_boxes_do_not_spend(self):
        box = self.create_box()
        key = box["keyItemId"]
        before = self.saved()
        for params in (dict(treasureId=box["treasureId"], useItem={key: 1}),
                       dict(treasureId=box["treasureId"], useItem={key: 2}),
                       dict(treasureId=box["treasureId"], useItem={"item07_0080002": 1}),
                       dict(treasureId=999999, useItem={}), dict(treasureId=box["treasureId"], useItem=[]),
                       dict(treasureId=box["treasureId"], useItem={key: True})):
            assert_failure(self, self.query("openTreasureBox", params))
            self.assertEqual(self.saved(), before)
        self.assertEqual(len([k for k in self.records if k[0] == "random-quest-treasure-v1"]), 0)
        # The same owned encounter remains recoverable, with no re-exploration.
        self.seed_for(box, opened=False)
        self.assertIs(self.okay(self.open(box))["open"], False)

    def test_cross_player_and_stale_run_boxes_rejected(self):
        box = self.create_box()
        before = self.saved()
        self.update(lambda p: p[KEY]["runs"]["1"]["treasure"].update(owner="someone-else"))
        assert_failure(self, self.open(box))
        self.states.save(before, self.pid)
        self.update(lambda p: p[KEY]["runs"]["1"]["treasure"].update(runId="expired"))
        assert_failure(self, self.open(box))
        self.states.save(before, self.pid)
        other = deepcopy(before)
        other["entity"]["playerId"] = "other-player"
        other.pop(KEY)
        self.states.save(other, "other-player")
        assert_failure(self, self.open(box, session={"playerId": "other-player"}))
        self.assertEqual(self.saved(), before)

    def test_pinned_pool_revision_refuses_changed_source_without_consumption(self):
        box = self.create_box()
        self.update(lambda p: p[KEY]["runs"]["1"]["treasure"].update(poolDigest="changed"))
        before = self.saved()
        self.assertIn("pinned", failure_message(self, self.open(box)))
        self.assertEqual(self.saved(), before)

    def test_full_character_inventory_overflows_to_one_durable_parcel(self):
        box = self.create_box()
        key, character_item = box["keyItemId"], "item01_0154801"
        self.update(lambda p: p.setdefault("items", {}).update({key: 1}))
        rewards = self.seed_for(box, item=character_item)
        real_limits = self.service._possession_limits

        def limits(player):
            result = deepcopy(real_limits(player))
            result["character"]["result"] = len(player["characters"])
            return result

        before = self.saved()
        with patch.object(self.service, "_possession_limits", side_effect=limits):
            body = self.okay(self.open(box, {key: 1}))
            after = self.saved()
            self.okay(self.open(box, {key: 1}))
        self.assertEqual(body["toInbox"], rewards)
        self.assertEqual(after["characters"], before["characters"])
        self.assertEqual(len(after["socialInbox"]["pending"]), 1)
        self.assertEqual(after["items"][key], 0)
        self.assertEqual(self.saved(), after)

    def test_delivery_error_and_commit_error_rollback_key_box_reward_and_receipt(self):
        box = self.create_box()
        key = box["keyItemId"]
        self.update(lambda p: p.setdefault("items", {}).update({key: 1}))
        before, records = self.saved(), deepcopy(self.records)
        with patch("app.business.treasure_box.grant_or_parcel", side_effect=ValueError("bad original definition")):
            assert_failure(self, self.open(box, {key: 1}))
        self.assertEqual((self.saved(), self.records), (before, records))
        self.fail_commit = True
        assert_failure(self, self.open(box, {key: 1}))
        self.assertEqual((self.saved(), self.records), (before, records))
        self.fail_commit = False
        self.assertIs(self.okay(self.open(box, {key: 1}))["open"], True)

    def test_every_real_pool_can_deliver_and_sampler_uses_every_active_slot(self):
        rewards = self.random.boxes.rewards
        for pool, row in self.data.tables["reward11_treasurebox"].items():
            seen = set()
            for seed in range(2500):
                chosen = rewards.select(pool, str(seed), "country01")
                self.assertEqual(len(chosen["components"]), 1)
                seen.add(chosen["components"]["A"]["slot"])
            expected = {i for i in range(1, 11) if row[f"itemId{i}"]}
            self.assertEqual(seen, expected, pool)
            # Actual key opening/grant for every pool, not a mock inventory.
            metal, number = pool.split("_")[1:]
            current = self.random.current(self.saved())
            box = self.create_box(metal=metal, pool=int(number), step=(current or {}).get("step", 0))
            self.update(lambda p: p.setdefault("items", {}).update({box["keyItemId"]: 1}))
            self.assertIs(self.okay(self.open(box, {box["keyItemId"]: 1}))["open"], True)


if __name__ == "__main__":
    unittest.main()
