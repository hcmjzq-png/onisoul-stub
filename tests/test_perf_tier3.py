from __future__ import annotations
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
CSC=Path(os.environ.get('WINDIR','C:/Windows'))/'Microsoft.NET/Framework/v4.0.30319/csc.exe'

class PerfTier3Tests(unittest.TestCase):
    @unittest.skipUnless(CSC.is_file(), 'Windows framework compiler required')
    def test_real_production_helper_budget_memory_404_downloads_and_read_callbacks(self):
        with tempfile.TemporaryDirectory() as folder:
            exe=Path(folder)/'runtime.exe'
            compile=subprocess.run([str(CSC),'/nologo','/optimize+','/out:'+str(exe),str(ROOT/'tools/client_perf_tier3.cs'),str(ROOT/'tests/fixtures/perf_tier3_runtime.cs')],capture_output=True,text=True,errors='replace')
            self.assertEqual(compile.returncode,0,compile.stdout+compile.stderr)
            result=subprocess.run([str(exe)],capture_output=True,text=True,errors='replace',timeout=30)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertIn('allocated_bytes=0',result.stdout)
            for evidence in ('download_wait_frames=20000','load_all_calls=0','mid_dispatch_cancel=passed'):
                self.assertIn(evidence,result.stdout)

    @unittest.skipUnless(os.environ.get('ONI_PERF_MONO') and os.environ.get('ONI_PERF_REFERENCES') and CSC.is_file(), 'set ONI_PERF_MONO and ONI_PERF_REFERENCES for shipped Mono execution')
    def test_production_helper_in_original_mono_against_controlled_stubs(self):
        from tools.check_perf_tier3_runtime import check
        result=check(Path(os.environ['ONI_PERF_REFERENCES']),CSC,Path(os.environ['ONI_PERF_MONO']))
        self.assertRegex(result['output'],r'runtime assertions=\d+')
        self.assertIn('original_mono_runtime_fixture=passed',result['output'])
        for evidence in ('download_wait_frames=20000','load_all_calls=0','mid_dispatch_cancel=passed'):
            self.assertIn(evidence,result['output'])

    def test_build_rejects_runtime_outputs_and_unapproved_base_before_build(self):
        from tools.build_perf_tier3 import build
        from tools.build_item25_client import offline_output
        with self.assertRaisesRegex(ValueError,'runtime'):
            offline_output(Path('OniSoul-Local') / 'Client' / 'tier3')
        with tempfile.TemporaryDirectory() as folder:
            original=Path(folder)/'old.unity3d'; original.write_bytes(b'old client')
            with self.assertRaisesRegex(ValueError,'baseline'):
                build(original,Path('unused'),Path('unused'),Path('unused'),Path('unused'),Path(folder)/'new')

if __name__=='__main__':unittest.main()
