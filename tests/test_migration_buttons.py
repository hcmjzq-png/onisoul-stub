import os
from pathlib import Path
import unittest

from tools.repair_migration_buttons import repair


class MigrationButtonsTest(unittest.TestCase):
    def test_unknown_source_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "unknown"):
            repair(b"unverified bundle")

    @unittest.skipUnless(os.environ.get("ONI_MIGRATION_BUTTON_SOURCE"), "requires original local prefab")
    def test_real_prefab_keeps_every_unrelated_payload_and_refuses_repatch(self):
        data, proof = repair(Path(os.environ["ONI_MIGRATION_BUTTON_SOURCE"]).read_bytes())
        self.assertEqual(proof["changed_object"], 4532)
        self.assertGreater(proof["preserved_other_payloads"], 4000)
        self.assertNotEqual(proof["source_sha256"], proof["sha256"])
        with self.assertRaisesRegex(ValueError, "unknown"):
            repair(data)
