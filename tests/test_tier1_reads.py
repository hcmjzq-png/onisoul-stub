"""Read-view consistency, time recovery, CAS and concurrent-write regressions."""
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from app.business.gameplay import GameplayService
from app.business.player_services import PlayerServices
from app.business.registry import Registry
from app.business.read_snapshots import READ_APIS, ReadSnapshots
from app.tables import TableCatalog
from tests.tier1_fixture import JsonStore, large_history

TABLES = Path(__file__).parent / "fixtures/gameplay/tables"


class ReadSnapshotTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        service = GameplayService(catalog=TableCatalog(TABLES), load_state=lambda p: {})
        with patch("time.time", return_value=1000):
            cls.player = large_history(service._create_player("p", username="synthetic"))

    def setUp(self):
        self.enterContext(patch("time.time", return_value=1000))
        self.store = JsonStore(self.player)
        self.service = self.new_service()
        self.registry = self.service.register(Registry())
        self.session = {"playerId": "p"}

    def new_service(self, cached=True):
        return GameplayService(catalog=TableCatalog(TABLES), load_state=self.store.load,
            save_state=self.store.save, read_version=self.store.version if cached else None)

    def dispatch(self, api, params=None):
        status, body = self.registry.dispatch(api, params or {}, self.session)
        self.assertEqual(status, 200)
        self.assertNotIn("errorReason", body)
        return body

    def test_large_scene_window_is_field_identical_with_one_load_and_no_writes(self):
        original = self.store.raw
        reference = self.new_service(False).register(Registry())
        apis = ("deck/getDecks", "deck/getCharacterStoreInfo", "deck/getProtectedCharacterIds",
                "deck/getProtectedEquipIds", "common/getCharacters", "common/getEquips",
                "common/getTactics", "deck/getDeckBonus", "politic/mission/getStatesFromAllMissions",
                "politic/mission/getMissionsInProgress", "common/getEventStatuses",
                "politic/map/getMapData", "politic/building/getBuildCounts", "politic/building/getDrafts")
        expected = {api: reference.dispatch(api, {}, self.session)[1] for api in apis}
        self.store.reads = 0
        for _ in range(2):
            for api in apis:
                self.assertEqual(self.dispatch(api), expected[api], api)
        # The first drafts projection adds item04 to the hot-reload dependency
        # signature; at most one extra refresh, never a per-RPC full load.
        self.assertLessEqual(self.store.reads, 2)
        self.assertEqual(self.store.writes, 0)
        self.assertEqual(self.store.raw, original)
        self.assertGreater(len(self.store.raw), 2_100_000)

    def test_response_mutation_and_accidental_getter_mutation_cannot_poison_snapshot(self):
        response = self.dispatch("deck/getDecks")
        response["attack"]["0"]["ids"].clear()
        view, _ = self.service._read_state("p")
        with self.assertRaises(TypeError):
            view["characters"]["1"]["skills"]["x"] = {"id": "forged"}
        with self.assertRaises(TypeError):
            view["lessonsDone"].append("forged")
        self.assertTrue(self.dispatch("deck/getDecks")["attack"]["0"]["ids"])

    def test_audited_identity_and_hud_queries_keep_the_same_scene_snapshot(self):
        apis = ("deck/getDecks", "common/getPlayerParams", "common/getPlayerEntity",
                "common/getPlayerCogid", "deck/getCharacterStoreInfo", "common/getCharacters",
                "politic/mission/getStatesFromAllMissions")
        with patch("time.time", return_value=1795804800), patch(
                "app.business.read_snapshots.time.monotonic", return_value=10):
            reference = self.new_service(False).register(Registry())
            expected = {api: reference.dispatch(api, {}, self.session)[1] for api in apis}
            self.dispatch("common/getPlayerParams")
            view, _ = self.service._read_state("p")
            before, reads, writes = self.store.raw, self.store.reads, self.store.writes
            for _ in range(2):
                for api in apis:
                    self.assertEqual(self.dispatch(api), expected[api], api)
                    self.assertIs(self.service._read_state("p")[0], view, api)
            self.assertEqual(self.store.reads, reads)
            self.assertEqual(self.store.writes, writes)
            self.assertEqual(self.store.raw, before)

    def test_hud_recovery_still_commits_once_and_writer_gets_stay_out_of_allowlist(self):
        now = 1795804800
        with patch("time.time", return_value=now):
            player = self.store.load("p")
            player["actionPoints"]["missionPoint"].update(point=0, confirmTime=now - 120.0)
            self.store.save(player, "p")
            writes = self.store.writes
            self.assertEqual(self.dispatch("common/getPlayerParams")["actionPoints"]["missionPoint"]["point"], 1)
            self.dispatch("common/getPlayerParams")
            self.assertEqual(self.store.writes, writes + 1)
        for api in ("common/stampLoginSheet", "common/getLoginStampSheet", "trophy/getTrophyProgress",
                    "common/increasePlayerLevel", "common/solvePlayerLevelCap", "deck/setDecks"):
            with self.subTest(api=api):
                self.assertNotIn(api, READ_APIS)
                self.service._read_state("p")
                self.assertTrue(self.service._reads.entries)
                self.service._guard(api, lambda params, session: {})({}, self.session)
                self.assertFalse(self.service._reads.entries)

    def test_peer_commit_invalidates_without_local_guard_and_preserves_history(self):
        self.dispatch("deck/getProtectedCharacterIds")
        peer = self.new_service(False)
        service = PlayerServices(peer)
        result = service.call("deck/setCharacterProtect",
            lambda p, q: service.protect(p, q, kind="characters", field="characterIds"),
            {"enable": True, "characterIds": [1]}, self.session)
        self.assertNotIn("errorReason", result)
        self.assertEqual(self.dispatch("deck/getProtectedCharacterIds"), {"0": "1"})
        saved = self.store.load("p")
        for key in ("storyQuestMvpV1", "localRaidV1", "giganticRaidsV1", "storyRewardIssuancesV1"):
            self.assertEqual(saved[key], self.player[key])

    def test_recovery_boundary_invalidates_and_settles_once(self):
        player = self.store.load("p")
        player["actionPoints"]["missionPoint"].update(point=0, confirmTime=990.0)
        self.store.save(player, "p")
        self.dispatch("deck/getDecks")
        writes = self.store.writes
        with patch("time.time", return_value=1110):
            self.dispatch("deck/getDecks")
            self.dispatch("deck/getCharacterStoreInfo")
        self.assertEqual(self.store.writes, writes + 1)
        self.assertEqual(self.store.load("p")["actionPoints"]["missionPoint"]["point"], 1)

    def test_failed_write_eviction_does_not_publish_uncommitted_changes(self):
        before = self.dispatch("deck/getProtectedCharacterIds")
        self.store.fail_save = True
        status, _ = self.registry.dispatch("deck/setCharacterProtect",
            {"enable": True, "characterIds": [1]}, self.session)
        self.assertEqual(status, 500)
        self.store.fail_save = False
        self.assertEqual(self.dispatch("deck/getProtectedCharacterIds"), before)

    def test_same_rpc_name_with_a_mutating_candidate_keeps_write_semantics(self):
        class Candidate(PlayerServices):
            def initialized_getter(self, player, params):
                player["candidateLedger"] = {"initialized": True}
                return {}
        candidate = Candidate(self.service)
        candidate.call("deck/getProtectedCharacterIds", candidate.initialized_getter, {}, self.session)
        self.assertEqual(self.store.load("p")["candidateLedger"], {"initialized": True})

    def test_map_restore_from_cached_view_is_atomic_and_retains_every_history(self):
        from tests.test_production_lifecycle import CASES, ProductionLifecycleTest
        f = ProductionLifecycleTest()
        f.setUp()
        self.addCleanup(f.doCleanups)
        with patch("time.time", return_value=1795804800):
            f.place(CASES["infinite_auto"])
        player = large_history(f.saved())
        store = JsonStore(player)
        service = GameplayService(catalog=f.catalog, load_state=store.load,
            save_state=store.save, read_version=store.version)
        service.automatic_production.clock = lambda: f.now
        registry = service.register(Registry())
        # Warm a clean view first, then exercise map's conditional write branch.
        registry.dispatch("deck/getDecks", {}, f.session)
        before = store.raw
        store.fail_save = True
        self.assertEqual(registry.dispatch("politic/map/getMapData", {}, f.session)[0], 500)
        self.assertEqual(store.raw, before)
        store.fail_save = False
        status, result = registry.dispatch("politic/map/getMapData", {}, f.session)
        self.assertEqual(status, 200)
        self.assertIn("1", result["producings"])
        self.assertEqual(store.writes, 1)
        registry.dispatch("politic/map/getMapData", {}, f.session)
        self.assertEqual(store.writes, 1)
        for key in ("storyQuestMvpV1", "localRaidV1", "giganticRaidsV1", "storyRewardIssuancesV1"):
            self.assertEqual(store.load("p")[key], player[key])

    def test_readers_and_peer_writer_never_observe_half_a_commit(self):
        # Pair fields in one save; the version probe and full read can race, but
        # every published view must be one complete durable revision.
        start = threading.Barrier(3)
        views = ReadSnapshots(self.store.version)

        def reader():
            start.wait()
            for _ in range(20):
                p, _ = views.read("p", "raw", lambda: (self.store.load("p"), False))
                self.assertEqual(p.get("left"), p.get("right"))

        def writer():
            start.wait()
            for i in range(5):
                p = self.store.load("p")
                p.update(left=i, right=i)
                self.store.save(p, "p")

        with ThreadPoolExecutor(max_workers=3) as pool:
            for future in (pool.submit(reader), pool.submit(reader), pool.submit(writer)):
                future.result()

    def test_bounded_eviction_expiry_and_unversioned_stores_do_not_reuse(self):
        loader_calls = []
        cache = ReadSnapshots(lambda p: (1, 1), maxsize=2, ttl=1)
        def load():
            loader_calls.append(1)
            return {"_revision": 1}, False
        with patch("app.business.read_snapshots.time.monotonic", return_value=5):
            for pid in ("a", "b", "c"):
                cache.read(pid, "raw", load)
            self.assertEqual(len(cache.entries), 2)
        with patch("app.business.read_snapshots.time.monotonic", return_value=7):
            cache.read("c", "raw", load)
        self.assertEqual(len(loader_calls), 4)
        cache = ReadSnapshots(None)
        cache.read("p", "raw", load); cache.read("p", "raw", load)
        self.assertEqual(len(loader_calls), 6)


if __name__ == "__main__":
    unittest.main()
