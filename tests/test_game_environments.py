"""Fail-closed profile selection and exact-owned-process identity checks."""
import unittest
import tempfile
import json
from pathlib import Path
from unittest.mock import patch
from tools.game_environments import Environments, same_process, validate_health


class GameEnvironmentsTest(unittest.TestCase):
    def test_backend_command_preserves_installed_overlay_signature_and_plain_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            evidence = root / 'assets/pc-source-verification.json'
            evidence.parent.mkdir(parents=True)
            evidence.write_text(json.dumps({'verified': True}), encoding='utf-8')
            manager = object.__new__(Environments)
            manager.root, manager.repo, manager.python = root, root / 'server', 'python.exe'
            manager.settings = {}
            for release in (None, 'local-library-captured-r25-20261123'):
                manager.settings = {'local_library_release': release}
                with patch.object(manager, 'mysql'), patch.object(manager, 'live', side_effect=lambda n: n == 'local-proxy'), \
                        patch.object(manager, 'spawn') as spawn, patch.object(manager, 'wait_health'), \
                        patch.object(manager, 'helper'), patch.object(manager, 'local_env', return_value={}), \
                        patch('tools.game_environments.listening_pids', return_value=[]):
                    manager.backend()
                command = spawn.call_args.args[1]
                if release:
                    self.assertEqual(command, ['python.exe', manager.repo / 'tools/local_library_overlay.py',
                        'serve-local', '--runtime', root, '--release', release, '--init-schema'])
                else:
                    self.assertEqual(command, ['python.exe', '-m', 'app.main', '--host', '127.0.0.1',
                                               '--port', '18081', '--init-schema'])

    def test_cloud_selection_does_not_enter_local_backend_or_overlay(self):
        manager = object.__new__(Environments)
        manager.settings = {'cloud_transport': 'ssh', 'local_library_release': 'local-library-captured-r25-20261123'}
        with patch('tools.game_environments.game_processes', return_value=[]), \
                patch('tools.game_environments.socket.getaddrinfo', return_value=[(None, None, None, None, ('127.0.0.1', 80))]), \
                patch.object(manager, 'live', return_value={'role': 'cloud', 'upstream_port': 19880, 'upstream_host': '127.0.0.1'}), \
                patch.object(manager, 'backend') as backend, patch.object(manager, 'helper') as helper, \
                patch.object(manager, 'tunnel') as tunnel, \
                patch.object(manager, 'wait_health', return_value={'build_id': 'fixture'}):
            manager.select('cloud')
        backend.assert_not_called()
        helper.assert_called_once_with('cloud')
        tunnel.assert_called_once()

    def test_local_cache_refresh_preserves_other_assets_and_cloud_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            cache = root / 'Client/cache/data7'
            cache.mkdir(parents=True)
            cloud = root / 'Cloud/cache'
            cloud.mkdir(parents=True)
            url = b'http://client-onisoul.86joy.com/client/pc/jp/assets/pbm/' + b'a' * 32 + b'.unity3d?r=0'
            (cache / 'background.d').write_bytes(b'Qt-header' + url + b'\0body')
            (cache / 'portrait.d').write_bytes(url.replace(b'/pbm/', b'/chara/'))
            (cloud / 'background.d').write_bytes(url)
            manager = object.__new__(Environments)
            manager.root = root
            manager.settings = {'local_client': str(root / 'Client')}
            self.assertEqual(manager.clear_local_background_cache(), 1)
            self.assertFalse((cache / 'background.d').exists())
            self.assertTrue((cache / 'portrait.d').exists())
            self.assertTrue((cloud / 'background.d').exists())
            manager.settings['local_client'] = str(root / 'Cloud')
            with self.assertRaises(RuntimeError):
                manager.clear_local_background_cache()

    def test_port_or_up_status_cannot_substitute_for_server_identity(self):
        for payload in ({'service': 'onisoul-stub', 'status': 'up'},
            {'service': 'onisoul-stub', 'status': 'up', 'environment': 'cloud', 'instance_id': 'other'},
            {'service': 'onisoul-stub', 'status': 'up', 'environment': 'local-test', 'instance_id': 'expected'}):
            with self.subTest(payload=payload), self.assertRaises(RuntimeError):
                validate_health(payload, 'cloud', 'expected')
        validate_health({'service': 'onisoul-stub', 'status': 'up', 'environment': 'cloud', 'instance_id': 'expected'}, 'cloud', 'expected')

    def test_reused_pid_different_executable_or_creation_is_not_owned(self):
        record = dict(pid=123, executable='C:/Python/python.exe', creation_100ns=23456)
        self.assertTrue(same_process(record, dict(record)))
        self.assertFalse(same_process(record, None))
        self.assertFalse(same_process(record, {**record, 'creation_100ns': 23457}))
        self.assertFalse(same_process(record, {**record, 'executable': 'C:/Other/python.exe'}))

    def test_open_client_prevents_switch_before_any_backend_or_gateway_change(self):
        manager = object.__new__(Environments)
        with patch('tools.game_environments.game_processes', return_value=[{'pid': 1}]), \
                patch.object(manager, 'live', return_value={'role': 'cloud'}), \
                patch.object(manager, 'backend') as backend, \
                patch.object(manager, 'stop') as stop, \
                self.assertRaisesRegex(RuntimeError, '关闭游戏'):
            manager.select('local-test')
        backend.assert_not_called()
        stop.assert_not_called()
