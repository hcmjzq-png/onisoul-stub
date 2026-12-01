from __future__ import annotations
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from tools import build_pc_shell as shell

ROOT=Path(__file__).resolve().parents[1]
CSC=Path(os.environ.get('WINDIR','C:/Windows'))/'Microsoft.NET/Framework/v4.0.30319/csc.exe'

class WebViewportTests(unittest.TestCase):
    def test_offline_browser_fixture_covers_generic_frame_and_rejects_bad_layout(self):
        from tools.check_widescreen_web import fixture,validate
        self.assertEqual(len(re.findall(r'<iframe ',fixture())),17)
        with self.assertRaises(ValueError):
            validate(dict(player=dict(x=8,y=42,width=1280,height=720),header=42),1280,720)
    def test_all_sixteen_frames_center_in_three_viewports(self):
        css=(ROOT/'assets/pc/web/client/app.css').read_text()
        frames=dict(re.findall(r'#(\w+)\s*\{([^}]+)\}',css))
        expected={'ranking','result','inbox','mailbox','onikuzi','booster','reward','treasure','mail','title','strategyMatch','siege','strategy','','siegeResult','chatConfirm'}
        self.assertEqual(set(frames),{name+'_frame' for name in expected}|{'bbs_frame'})
        for name,body in frames.items():
            values=dict(re.findall(r'([\w-]+):\s*([^;]+);',body))
            if name=='bbs_frame':
                self.assertEqual(values['width'],'100%');self.assertEqual(values['height'],'100%');continue
            w,h=float(values['width'][:-2]),float(values['height'][:-2])
            self.assertEqual(values['left'],'50%');self.assertEqual(values['top'],'50%')
            for width,height in ((1920,1080),(1600,900),(1280,720)):
                left=width/2+float(values['margin-left'][:-2]);top=height/2+float(values['margin-top'][:-2])
                self.assertEqual((left+w/2,top+h/2),(width/2,height/2),name)
                self.assertGreaterEqual(left,0);self.assertGreaterEqual(top,0)

    def test_environment_marker_survives_hidden_header_and_static_no_cache(self):
        from app.environment import mark_html
        from app.transport.static import _cache_control,NO_STORE
        text=(ROOT/'assets/pc/web/client/app.html').read_bytes()
        with patch.dict(os.environ,ONI_ENVIRONMENT='local-test',ONI_INSTANCE_ID='test-1080p-52',ONI_BUILD_ID='item52'):
            marked=mark_html(text).decode()
        self.assertIn('<title>鬼武者魂｜本地测试服</title>',marked)
        self.assertRegex(marked,r'p.header\s*\{\s*display: none;')
        self.assertNotRegex(marked,r'\b\d+(?:vw|vh)\b')
        self.assertIn('viewport.width, viewport.height',marked)
        self.assertIn('layout=item52-v1',marked)
        for name in ('app.html','app.css','unityProxy.js','app.unity3d','viewport.js'):
            self.assertEqual(_cache_control(Path(name)),NO_STORE)

    @unittest.skipUnless(shutil.which('node'),'Node JS VM not installed')
    def test_real_js_resize_overlay_and_install_branch(self):
        result=subprocess.run(['node',str(ROOT/'tests/fixtures/widescreen_viewport.js'),str(ROOT)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

class ShellBuildTests(unittest.TestCase):
    def test_unknown_and_repatch_inputs_rejected(self):
        with self.assertRaisesRegex(ValueError,'SHA256'): shell.patch(b'unknown','borderless1080')
    def test_runtime_output_forbidden(self):
        with self.assertRaises(ValueError): shell.offline(Path('OniSoul-Local') / 'Client' / 'overwritten.exe')
    @unittest.skipUnless(os.environ.get('ONI_QT_ORIGINAL'),'set ONI_QT_ORIGINAL for original PE byte verification')
    def test_three_modes_manifest_geometry_resources_checksum_and_determinism(self):
        original=Path(os.environ['ONI_QT_ORIGINAL']).read_bytes()
        for mode,(width,height) in shell.MODES.items():
            candidate,proof=shell.patch(original,mode);shell.verify(candidate,mode)
            self.assertEqual(candidate,shell.patch(original,mode)[0])
            self.assertEqual((proof['width'],proof['height']),(width,height))
            self.assertIn(b'Microsoft.VC90.CRT',shell.manifest(candidate))
            # Original code/data and icon resource content remain byte-exact
            # except the enumerated operand/branch edits and manifest pointer.
            layout=shell.pe_layout(original);entry=shell.manifest_entry(original,layout)
            allowed=set(range(entry,entry+8))
            for change in proof['changes']:
                offset=int(change['offset'],16);allowed.update(range(offset,offset+len(bytes.fromhex(change['before']))))
            for section in layout['sections']:
                start,end=section['raw'],section['raw']+section['size']
                differences={i for i in range(start,end) if original[i]!=candidate[i]}
                self.assertLessEqual(differences,allowed)
            with self.assertRaisesRegex(ValueError,'SHA256'): shell.patch(candidate,mode)

@unittest.skipUnless(CSC.is_file(),'Windows framework compiler not installed')
class RuntimeBehaviorTests(unittest.TestCase):
    def test_launcher_geometry_without_starting_windows_or_a_client(self):
        with tempfile.TemporaryDirectory() as folder:
            exe=Path(folder)/'launcher-test.exe'
            result=subprocess.run([str(CSC),'/nologo','/main:LauncherTest','/out:'+str(exe),str(ROOT/'tools/pc_window_launcher.cs'),str(ROOT/'tests/fixtures/window_launcher_test.cs')],capture_output=True,text=True,errors='replace')
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            result=subprocess.run([str(exe)],capture_output=True,text=True,errors='replace')
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_real_runtime_helper_across_scenes_resizes_and_chat_toggles(self):
        with tempfile.TemporaryDirectory() as folder:
            exe=Path(folder)/'probe.exe'
            result=subprocess.run([str(CSC),'/nologo','/out:'+str(exe),str(ROOT/'tools/client_widescreen.cs'),str(ROOT/'tests/fixtures/widescreen_runtime.cs')],capture_output=True,text=True,errors='replace')
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            result=subprocess.run([str(exe)],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertIn('runtime assertions=',result.stdout)

if __name__=='__main__':unittest.main()
