import os
from pathlib import Path
from unittest import TestCase, skipUnless

from app.tables import TableCatalog
from tools.audit_vs_rules import audit


@skipUnless(os.environ.get("ONI_VS_TABLE_DIR"), "requires installed original combat tables")
class VsOriginalTablesTest(TestCase):
    def test_original_pools_compile_and_missing_reward_bases_are_reported(self):
        proof = audit(TableCatalog(Path(os.environ["ONI_VS_TABLE_DIR"])))
        self.assertEqual(proof["catalogs"]["equipSkill"], {"ready": 71, "unimplemented_reward_base": 4})
        self.assertEqual(proof["catalogs"]["skill"]["unimplemented_reward_base"], 1)
        for source, expected in (("skillRefreshG2", 154), ("skillRefreshG4", 205), ("skillRefreshG6", 134)):
            self.assertEqual(proof["catalogs"][source], {"ready": expected}, source)
        # A usable acquisition pool does not erase gaps in the wider catalogue.
        self.assertGreater(proof["catalogs"]["skill"].get("missing_description", 0), 0)
        self.assertTrue(proof["unresolved_settlement"])
