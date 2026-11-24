from pathlib import Path
import shutil
import subprocess
from unittest import TestCase, skipUnless


class RaidWebTests(TestCase):
    @skipUnless(shutil.which('node'), 'requires Node for the authored web bridge')
    def test_original_bridge_paging_rewards_and_close(self):
        result = subprocess.run(['node', str(Path(__file__).with_name('raid_web_test.js'))],
                                capture_output=True, text=True, encoding='utf8')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
