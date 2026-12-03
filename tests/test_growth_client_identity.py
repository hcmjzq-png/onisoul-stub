"""Compile and execute the actual PrepareMutation method, without a client."""
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
CSC = shutil.which("csc") or str(Path(os.environ.get("WINDIR", "C:/Windows")) /
                               "Microsoft.NET/Framework64/v4.0.30319/csc.exe")


@unittest.skipUnless(os.name == "nt" and Path(CSC).is_file(), "requires Windows .NET C# compiler")
class GrowthClientIdentityTests(unittest.TestCase):
    def test_actual_source_hook_keeps_one_identity_for_retry_and_new_one_for_new_click(self):
        source = (ROOT / "tools/client_paid_pack_compat.cs").read_text(encoding="utf8")
        method = source[source.index("    public static void PrepareMutation("):
                        source.index("    // Original send/getStatus")]
        harness = '''using System; using System.Collections;
class Harness {
    private static string travelJourney;
    METHOD
    static void Main() {
        string[] apis = { "deck/powerUpCharacter", "deck/powerUpEquip", "deck/gradeUpCharacter",
            "deck/gradeUpEquip", "deck/inheritCharacterSkill", "deck/setSkillcoins", "deck/setSkillSlot",
            "deck/sellTactics", "deck/transferStoreCharacters", "deck/enlargeCharacterLimit",
            "deck/extendCharacterStore", "deck/enlargeEquipLimit", "deck/useStorageExpansionItem" };
        foreach(string api in apis) {
            Hashtable first = new Hashtable(); first["token"] = "real-session";
            PrepareMutation(api, first);
            string op = Convert.ToString(first["operationId"]);
            Guid.ParseExact(op,"N");
            PrepareMutation(api, first);
            if(Convert.ToString(first["operationId"]) != op || Convert.ToString(first["token"]) != "real-session")
                throw new Exception("retry identity or token changed");
            Hashtable second = new Hashtable(); PrepareMutation(api, second);
            if(Convert.ToString(second["operationId"]) == op) throw new Exception("new click reused identity");
        }
        Hashtable read = new Hashtable(); PrepareMutation("common/getEquips", read);
        if(read.Count != 0) throw new Exception("read mutated");
        Hashtable explicitId = new Hashtable(); explicitId["operationId"] = "caller-identity";
        PrepareMutation("deck/setSkillSlot", explicitId);
        if(Convert.ToString(explicitId["operationId"]) != "caller-identity") throw new Exception("explicit id overwritten");
        PrepareMutation("deck/setSkillSlot", null);
        Console.WriteLine(apis.Length + " card intent hooks passed");
    }
}'''.replace("METHOD", method)
        with TemporaryDirectory() as folder:
            source_path, binary = Path(folder) / "Harness.cs", Path(folder) / "Harness.exe"
            source_path.write_text(harness, encoding="utf8")
            result = subprocess.run([CSC, "/nologo", "/warn:0", "/out:" + str(binary), str(source_path)],
                                    capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout.decode(errors="replace"))
            result = subprocess.run([str(binary)], capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
            self.assertIn(b"13 card intent hooks passed", result.stdout)
