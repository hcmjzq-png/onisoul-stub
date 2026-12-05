from pathlib import Path
import os
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]
CSC = Path(os.environ.get("WINDIR", "C:/Windows")) / "Microsoft.NET/Framework/v4.0.30319/csc.exe"
MCS = shutil.which("mcs")
MONO = shutil.which("mono")


class DeckCardsClientTest(unittest.TestCase):
    @unittest.skipUnless(CSC.is_file() or MCS and MONO, "C# compiler and runtime required")
    def test_front_back_lifecycle_and_cache_budget(self):
        with TemporaryDirectory() as scratch:
            exe = Path(scratch) / "deck-cards.exe"
            sources = [ROOT / "tools/client_deck_cards.cs", ROOT / "tests/fixtures/deck_cards_runtime.cs"]
            if CSC.is_file():
                compile_command = [CSC, "/nologo", "/define:DECK_TEST", "/out:" + str(exe), *sources]
                execute_command = [exe]
            else:
                compile_command = [MCS, "-define:DECK_TEST", "-out:" + str(exe), *sources]
                execute_command = [MONO, exe]
            result = subprocess.run(compile_command, capture_output=True, text=True, errors="replace", timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run(execute_command, capture_output=True, text=True, errors="replace", timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("deck-card lifecycle and LRU passed", result.stdout)
