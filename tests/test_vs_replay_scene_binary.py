"""Check a built replay scene against the actual preceding mypage scene."""
import os
from pathlib import Path
import unittest

from tools.port_ps3_quest_scene import load, sha
from tools.namespace_bundle_dependencies import build


@unittest.skipUnless(all(os.environ.get(k) for k in (
    "ONI_VS_REPLAY_BEFORE", "ONI_VS_REPLAY_AFTER", "ONI_VS_MYPAGE")), "requires local converted PC scenes")
class VsReplaySceneBinaryTest(unittest.TestCase):
    @unittest.skipUnless(all(os.environ.get(k) for k in ("ONI_VS_PREFABS_BEFORE", "ONI_VS_PREFABS_AFTER")),
                         "requires local battle prefabs")
    def test_battle_prefabs_resolve_the_same_private_dependencies_as_the_scene(self):
        before, = load(Path(os.environ["ONI_VS_PREFABS_BEFORE"]), 7).files.values()
        after, = load(Path(os.environ["ONI_VS_PREFABS_AFTER"]), 7).files.values()
        old_scene = load(Path(os.environ["ONI_VS_REPLAY_BEFORE"]), 7).files
        scene = load(Path(os.environ["ONI_VS_REPLAY_AFTER"]), 7).files
        payloads = lambda sf: {o.path_id: (o.class_id, sha(o.get_raw_data())) for o in sf.objects.values()}
        self.assertEqual(payloads(before), payloads(after))
        self.assertEqual(len(after.objects), 12551)
        for old, new in zip(before.externals, after.externals):
            original = next((sf for name, sf in old_scene.items() if name.casefold() == old.path.casefold()), None)
            if original is None:
                self.assertEqual(old.path, new.path)
                continue
            self.assertNotEqual(old.path, new.path)
            actual, = [sf for name, sf in scene.items() if name.casefold() == new.path.casefold()]
            self.assertTrue(set(payloads(original)) <= set(payloads(actual)))
            self.assertEqual(payloads(original), payloads(actual))

    def test_scene_can_coexist_with_history_and_preserves_all_object_payloads(self):
        original_path = Path(os.environ["ONI_VS_REPLAY_BEFORE"])
        built, proof = build(original_path, sha(original_path.read_bytes()), "vs-replay-scene")
        self.assertEqual(built, Path(os.environ["ONI_VS_REPLAY_AFTER"]).read_bytes())
        self.assertEqual(proof["preserved_objects"], 764)
        before = load(Path(os.environ["ONI_VS_REPLAY_BEFORE"]), 7).files
        after = load(Path(os.environ["ONI_VS_REPLAY_AFTER"]), 7).files
        history = load(Path(os.environ["ONI_VS_MYPAGE"]), 7).files
        self.assertTrue(set(before) & set(history))  # Reproduces the old collision.
        self.assertFalse({n.casefold() for n in after} & {n.casefold() for n in history})
        for name, original in before.items():
            signature = {o.path_id: (o.type_id, o.class_id, sha(o.get_raw_data()))
                         for o in original.objects.values()}
            candidates = [sf for sf in after.values() if signature == {
                o.path_id: (o.type_id, o.class_id, sha(o.get_raw_data())) for o in sf.objects.values()}]
            self.assertEqual(len(candidates), 1, name)
            actual = candidates[0]
            self.assertEqual(len(original.externals), len(actual.externals))
            for old, new in zip(original.externals, actual.externals):
                target = next((sf for key, sf in before.items() if key.casefold() == old.path.casefold()), None)
                if target is None:
                    self.assertEqual(old.path, new.path)
                    continue
                remapped, = [sf for key, sf in after.items() if key.casefold() == new.path.casefold()]
                self.assertEqual({o.path_id: sha(o.get_raw_data()) for o in target.objects.values()},
                                 {o.path_id: sha(o.get_raw_data()) for o in remapped.objects.values()})
