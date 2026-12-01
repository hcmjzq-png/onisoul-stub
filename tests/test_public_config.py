import contextlib
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from tools import check_public_config as check


class PublicConfigTest(unittest.TestCase):
    def stage(self, folder, name, content):
        path = folder / name
        path.write_text(content, encoding='utf-8')
        subprocess.run(['git', 'add', '--', name], cwd=folder, check=True, capture_output=True)

    def run_check(self, folder):
        out = io.StringIO()
        with mock.patch.object(check, 'ROOT', folder), mock.patch('sys.argv', ['check', '--staged']), contextlib.redirect_stdout(out):
            code = check.main()
        return code, out.getvalue()

    def test_staged_address_cannot_be_hidden_by_working_copy(self):
        address = '.'.join(['8'] * 4)
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            subprocess.run(['git', 'init', '-q'], cwd=folder, check=True)
            self.stage(folder, 'config.txt', 'host=' + address)
            (folder / 'config.txt').write_text('host=<server>', encoding='utf-8')
            code, output = self.run_check(folder)
            self.assertEqual(code, 1)
            self.assertIn('public IPv4 literal', output)
            self.assertNotIn(address, output)

    def test_private_artifact_and_credential_are_rejected_without_values(self):
        credential = 'ghp_' + 'synthetic' * 5
        key_header = '-----BEGIN ' + 'OPENSSH PRIVATE KEY-----'
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            subprocess.run(['git', 'init', '-q'], cwd=folder, check=True)
            self.stage(folder, 'connection.local.json', '{}')
            self.stage(folder, 'notes.txt', credential + '\n' + key_header)
            code, output = self.run_check(folder)
            self.assertEqual(code, 1)
            self.assertIn('private configuration', output)
            self.assertIn('notes.txt:1: credential material', output)
            self.assertIn('notes.txt:2: credential material', output)
            self.assertNotIn(credential, output)
            self.assertNotIn(key_header, output)

    def test_forced_project_manager_files_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            subprocess.run(['git', 'init', '-q'], cwd=folder, check=True)
            (folder / '.gitignore').write_text('GEMINI.md\n.pm/\n', encoding='utf-8')
            names = ['GEMINI.md', 'nested/GEMINI.md', '.pm/log.txt', 'nested/.pm/log.txt']
            for name in names:
                path = folder / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'\xff\xfe\x00')
            subprocess.run(['git', 'add', '-f', '--', *names], cwd=folder, check=True, capture_output=True)
            code, output = self.run_check(folder)
            self.assertEqual(code, 1)
            for name in names:
                self.assertIn(f'{name}:1: private configuration or credential artifact is tracked\n', output)
            self.assertIn('checked=4 findings=4', output)

    def test_private_paths_report_only_file_line_and_reason(self):
        examples = (
            ('C:' + r'\Users\Synthetic Account\work', 'personal Windows profile path'),
            ('c:' + '/users/PublicAccount/work', 'personal Windows profile path'),
            ('D:' + r'\\Users\\SyntheticAccount\\work', 'personal Windows profile path'),
            ('file:///' + 'C:/test/asset', 'local drive file URI'),
            ('FILE:///' + 'd:/test/asset', 'local drive file URI'),
            ('D:/' + 'OniSoul-Local/server', 'private local runtime path'),
            ('e:' + r'\onisoul-local-backups\snapshot', 'private local runtime path'),
        )
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            subprocess.run(['git', 'init', '-q'], cwd=folder, check=True)
            self.stage(folder, 'paths.txt', '\n'.join(value for value, _ in examples))
            code, output = self.run_check(folder)
            self.assertEqual(code, 1)
            for line, (value, reason) in enumerate(examples, 1):
                self.assertIn(f'paths.txt:{line}: {reason}; use a placeholder\n', output)
                self.assertNotIn(value, output)
            self.assertIn(f'checked=1 findings={len(examples)}', output)

    def test_protocol_examples_and_versions_remain_allowed(self):
        content = (
            b'loopback=127.0.0.1 lan=192.168.1.2 example=192.0.2.1 version=9.1.0.7988\n'
            b'<server> <client-root> <local-root> /srv/onisoul/server\n'
            b'C:/Users/<username>/work C:/Users/Public/files C:/Users/Default\n'
            br'D:\USERS\PUBLIC\files D:\Users\<username>\work'
        )
        self.assertEqual(check.inspect('.env.example', content), [])
        self.assertEqual(check.inspect('docs/GEMINI.md.example', content), [])
        self.assertEqual(check.inspect('docs/.pm-example/log.txt', content), [])
        self.assertEqual(check.inspect('asset.png', b'\xff\xfe\x00'), [])


if __name__ == '__main__':
    unittest.main()
