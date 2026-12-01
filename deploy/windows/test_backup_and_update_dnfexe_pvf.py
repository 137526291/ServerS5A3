"""Exercise backup naming and fingerprint rewrites on temporary files; no Docker or client writes."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('pairing_tool_tests',
                                              Path(__file__).with_name('backup_and_update_dnfexe_pvf.py'))
pairing = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pairing)

OLD = 'c' * 64
NEW = 'b' * 64


class PairingToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.backup = self.root / 'backup'
        self.backup.mkdir()

    @staticmethod
    def write(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8', newline='\n')
        return path

    def test_supported_exe_replaces_active_line_and_keeps_previous_value(self):
        path = self.write(self.root / 'local_client.py',
                          'import hashlib\n'
                          f'# SUPPORTED_EXE = "{OLD}"  # legacy\n'
                          f'SUPPORTED_EXE = "{OLD}"  # current\n'
                          'API = "http://127.0.0.1:17002"\n')
        self.assertTrue(pairing.update_supported_exe(path, NEW, 'DNF90 client 2026-11-26'))
        text = path.read_text(encoding='utf-8')
        self.assertIn(f'# SUPPORTED_EXE = "{OLD}"  # replaced', text)
        self.assertIn(f'SUPPORTED_EXE = "{NEW}"  # DNF90 client 2026-11-26', text)
        self.assertIn('API = "http://127.0.0.1:17002"', text)
        self.assertEqual(pairing.supported_exe(path), NEW)
        self.assertFalse(pairing.update_supported_exe(path, NEW, 'DNF90 client 2026-11-26'))
        self.assertEqual(path.read_text(encoding='utf-8'), text)

    def test_supported_exe_normalizes_an_uppercase_paste(self):
        path = self.write(self.root / 'local_client.py',
                          f'SUPPORTED_EXE = "{NEW.upper()}"  # pasted from Get-FileHash\n')
        self.assertTrue(pairing.update_supported_exe(path, NEW, 'note'))
        lines = path.read_text(encoding='utf-8').split('\n')
        self.assertEqual(lines[0], f'SUPPORTED_EXE = "{NEW}"  # pasted from Get-FileHash')
        self.assertEqual(sum(1 for line in lines if line.startswith('SUPPORTED_EXE =')), 1)

    def test_supported_exe_refuses_ambiguous_declarations(self):
        path = self.write(self.root / 'local_client.py',
                          f'SUPPORTED_EXE = "{OLD}"\nSUPPORTED_EXE = "{NEW}"\n')
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            pairing.supported_exe(path)

    def test_buff_group_entry_added_then_flipped_explicitly(self):
        path = self.write(self.root / 'manage.py',
                          'TAG_BUFF_CLIENTS = frozenset()\n'
                          'BUFF_GROUP_CLIENTS = {\n'
                          f'    "{OLD}": "on",  # V212\n'
                          '    **{identity: "on" for identity in TAG_BUFF_CLIENTS},\n'
                          '}\n'
                          'OTHER = {}\n')
        self.assertIsNone(pairing.buff_group_mode(path, NEW))
        self.assertIsNone(pairing.effective_buff_group_mode(path, NEW))
        self.assertTrue(pairing.update_buff_group_clients(path, NEW, 'off', 'DNF90 2026-11-26 client'))
        self.assertEqual(pairing.buff_group_mode(path, NEW), 'off')
        self.assertEqual(pairing.buff_group_mode(path, OLD), 'on')
        text = path.read_text(encoding='utf-8')
        self.assertLess(text.index(NEW), text.index('}\nOTHER'))
        self.assertFalse(pairing.update_buff_group_clients(path, NEW, 'off', 'repeat'))
        self.assertEqual(path.read_text(encoding='utf-8'), text)
        self.assertTrue(pairing.update_buff_group_clients(path, NEW, 'on', 'verified'))
        self.assertEqual(pairing.buff_group_mode(path, NEW), 'on')
        self.assertIn('DNF90 2026-11-26 client', path.read_text(encoding='utf-8'))
        self.assertFalse(pairing.update_buff_group_clients(path, NEW, 'on', 'verified'))

    def test_buff_group_merged_set_client_is_on_and_never_overridden(self):
        """The public V217 EXE is "on" through RAID_SHOP/TAG sets; an explicit off line would lie."""
        path = self.write(self.root / 'manage.py',
                          f'TAG_BUFF_CLIENTS = frozenset(("{NEW}",))\n'
                          'BUFF_GROUP_CLIENTS = {\n'
                          f'    "{OLD}": "off",\n'
                          '    **{identity: "on" for identity in TAG_BUFF_CLIENTS},\n'
                          '}\n')
        self.assertIsNone(pairing.buff_group_mode(path, NEW))
        self.assertEqual(pairing.effective_buff_group_mode(path, NEW), 'on')
        text = path.read_text(encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'already on'):
            pairing.update_buff_group_clients(path, NEW, 'off', 'unverified')
        self.assertEqual(path.read_text(encoding='utf-8'), text)

    def test_gm_config_keeps_the_existing_upper_case_style(self):
        runtime = self.root / 'runtime'
        server = self.write(runtime / 'data' / 'Script.pvf', 'pvf')
        gm = self.write(self.root / 'gm.json',
                        json.dumps({"pvfPath": str(server), "pvfSha256": OLD.upper()}) + '\n')
        changed, warning = pairing.update_gm_config(gm, server, NEW)
        self.assertTrue(changed)
        self.assertIsNone(warning)
        self.assertEqual(json.loads(gm.read_text(encoding='utf-8'))['pvfSha256'], NEW.upper())

    def test_backup_runtime_covers_pvf_manifest_and_channel_tables(self):
        runtime = self.root / 'runtime'
        self.write(runtime / 'data' / 'Script.pvf', 'pvf')
        self.write(runtime / 'data' / 'manifest.json', json.dumps({"pvf_sha256": OLD}) + '\n')
        self.write(runtime / 'data' / 'channel.override.etc', 'table')
        self.write(runtime / 'instance.json', json.dumps({"client_dir": ""}) + '\n')
        entries = pairing.backup_runtime(runtime, self.backup, None)
        self.assertEqual({entry['name'] for entry in entries},
                         {'channel.override.etc', 'instance.json', 'manifest.json',
                          'Script.pvf.' + pairing.digest(runtime / 'data' / 'Script.pvf')[:8]})

    def test_gm_config_digest_follows_the_server_pvf_only(self):
        runtime = self.root / 'runtime'
        server = self.write(runtime / 'data' / 'Script.pvf', 'pvf')
        gm = self.write(self.root / 'gm.json',
                        json.dumps({"pvfPath": str(server), "pvfSha256": OLD,
                                    "listen": "127.0.0.1:18112"}, indent=2) + '\n')
        changed, warning = pairing.update_gm_config(gm, server, NEW)
        self.assertTrue(changed)
        self.assertIsNone(warning)
        self.assertEqual(pairing.gm_pvf_sha256(gm), NEW)
        self.assertEqual(json.loads(gm.read_text(encoding='utf-8'))['listen'], '127.0.0.1:18112')
        foreign = self.write(self.root / 'other.pvf', 'pvf')
        other = self.write(self.root / 'gm2.json',
                           json.dumps({"pvfPath": str(foreign), "pvfSha256": OLD}) + '\n')
        changed, warning = pairing.update_gm_config(other, server, NEW)
        self.assertFalse(changed)
        self.assertIn('pvfPath', warning)
        self.assertEqual(pairing.gm_pvf_sha256(other), OLD)

    def test_backup_copy_keeps_distinct_versions_once(self):
        source = self.write(self.root / 'Script.pvf', 'one')
        name = f'Script.pvf.{pairing.digest(source)[:8]}'
        first = pairing.backup_copy(source, self.backup, name)
        self.assertEqual(first.read_text(encoding='utf-8'), 'one')
        self.assertEqual(pairing.backup_copy(source, self.backup, name), first)
        self.write(source, 'two')
        second = pairing.backup_copy(source, self.backup, name)
        self.assertNotEqual(second, first)
        self.assertEqual(second.read_text(encoding='utf-8'), 'two')
        self.assertEqual(second.name, f'{name}.{pairing.digest(source)[:8]}')

    def test_resolve_client_dir_requires_the_pair_and_reads_instance(self):
        client = self.root / 'client'
        client.mkdir()
        self.write(client / 'DNF.exe', 'exe')
        runtime = self.root / 'runtime'
        with self.assertRaisesRegex(ValueError, 'missing Script.pvf'):
            pairing.resolve_client_dir(client, runtime)
        self.write(client / 'Script.pvf', 'pvf')
        self.assertEqual(pairing.resolve_client_dir(str(client), runtime), client.resolve())
        self.write(runtime / 'instance.json', json.dumps({"client_dir": str(client)}))
        self.assertEqual(pairing.resolve_client_dir(None, runtime), client.resolve())

    def test_sync_server_pvf_restores_pvf_and_channel_table_after_a_failed_prepare(self):
        runtime = self.root / 'runtime'
        target = self.write(runtime / 'data' / 'Script.pvf', 'old')
        channel = self.write(runtime / 'data' / 'channel.override.etc', 'baseline')
        entries = [pairing.record(target, self.backup, 'Script.pvf.old', '更新前的服务端 PVF'),
                   pairing.record(channel, self.backup, 'channel.override.etc', '更新前的频道表')]
        client_pvf = self.write(self.root / 'client.pvf', 'new')

        def explode(*_args, **_kwargs):
            channel.write_text('extracted', encoding='utf-8', newline='\n')
            raise subprocess.CalledProcessError(1, ['manage.py', 'prepare'])

        with patch.object(pairing, 'run_command', side_effect=explode):
            with self.assertRaisesRegex(ValueError, 'restored'):
                pairing.sync_server_pvf(runtime, client_pvf, pairing.digest(client_pvf),
                                        False, False, entries)
        self.assertEqual(target.read_text(encoding='utf-8'), 'old')
        self.assertEqual(channel.read_text(encoding='utf-8'), 'baseline')

    def test_sync_server_pvf_skips_prepare_when_already_aligned(self):
        runtime = self.root / 'runtime'
        target = self.write(runtime / 'data' / 'Script.pvf', 'new')
        self.write(runtime / 'data' / 'manifest.json',
                   json.dumps({"pvf_sha256": pairing.digest(target)}) + '\n')
        with patch.object(pairing, 'run_command', side_effect=AssertionError('docker must not run')):
            self.assertEqual(pairing.sync_server_pvf(runtime, target, pairing.digest(target),
                                                     False, False, []), 'already-prepared')

    def test_skip_prepare_returns_without_running_docker(self):
        runtime = self.root / 'runtime'
        target = self.write(runtime / 'data' / 'Script.pvf', 'old')
        with patch.object(pairing, 'run_command', side_effect=AssertionError('docker must not run')):
            self.assertEqual(pairing.sync_server_pvf(runtime, target, 'e' * 64, False, True, []), 'skipped')

    def test_readme_documents_backups_and_rollback(self):
        runtime = self.root / 'runtime'
        server = self.write(runtime / 'data' / 'Script.pvf', 'old')
        entry = pairing.record(server, self.backup, 'Script.pvf.12345678', '更新前的服务端 PVF')
        text = pairing.render_readme({
            "title": "2026-11-26 DNF.exe / Script.pvf 备份与更新",
            "backup_dir": str(self.backup), "runtime": str(runtime),
            "client_dir": str(self.root / 'client'), "timestamp": "2026-11-26T00:00:00+08:00",
            "exe_sha256": NEW, "pvf_sha256": OLD,
            "entries": [entry], "actions": ["已备份"], "warnings": ["需要确认"],
        })
        self.assertIn('Script.pvf.12345678', text)
        self.assertIn('## 回滚', text)
        self.assertIn('Copy-Item', text)
        self.assertIn('需要确认', text)

    def test_report_accepts_aligned_fingerprints(self):
        runtime = self.root / 'runtime'
        client = self.root / 'client'
        exe = self.write(client / 'DNF.exe', 'exe')
        pvf = self.write(client / 'Script.pvf', 'pvf')
        self.write(runtime / 'data' / 'Script.pvf', 'pvf')
        self.write(runtime / 'data' / 'manifest.json',
                   json.dumps({"pvf_sha256": pairing.digest(pvf)}) + '\n')
        local = self.write(self.root / 'local_client.py',
                           f'SUPPORTED_EXE = "{pairing.digest(exe)}"\n')
        manage = self.write(self.root / 'manage.py',
                            'BUFF_GROUP_CLIENTS = {\n'
                            f'    "{pairing.digest(exe)}": "off",\n'
                            '}\n')
        gm = self.write(self.root / 'gm.json',
                        json.dumps({"pvfPath": str(runtime / 'data' / 'Script.pvf'),
                                    "pvfSha256": pairing.digest(pvf)}) + '\n')
        with patch.object(pairing, 'LOCAL_CLIENT', local), patch.object(pairing, 'MANAGE', manage):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                code = pairing.report(client, runtime, gm)
        self.assertEqual(code, 0, output.getvalue())


    def test_main_backs_up_and_aligns_without_docker(self):
        client = self.root / 'client'
        exe = self.write(client / 'DNF.exe', 'exe')
        pvf = self.write(client / 'Script.pvf', 'pvf')
        runtime = self.root / 'runtime'
        local = self.write(self.root / 'local_client.py', f'SUPPORTED_EXE = "{OLD}"\n')
        manage = self.write(self.root / 'manage.py',
                            'BUFF_GROUP_CLIENTS = {\n'
                            f'    "{OLD}": "on",\n'
                            '}\n')
        gm = self.write(self.root / 'gm.json',
                        json.dumps({"pvfPath": str(runtime / 'data' / 'Script.pvf'),
                                    "pvfSha256": OLD}) + '\n')
        argv = ["--client-dir", str(client), "--runtime-dir", str(runtime),
                "--backup-dir", str(self.backup), "--gm-config", str(gm), "--skip-prepare"]
        with patch.object(pairing, 'LOCAL_CLIENT', local), patch.object(pairing, 'MANAGE', manage):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                code = pairing.main(argv)
        self.assertEqual(code, 0, output.getvalue())
        self.assertEqual(pairing.supported_exe(local), pairing.digest(exe))
        self.assertEqual(pairing.buff_group_mode(manage, pairing.digest(exe)), 'off')
        self.assertEqual(pairing.gm_pvf_sha256(gm), OLD)
        names = {path.name for path in self.backup.iterdir()}
        self.assertIn('README.md', names)
        self.assertIn('runs.log', names)
        self.assertIn(f'DNF.exe.{pairing.digest(exe)[:8]}', names)
        self.assertIn(f'Script.pvf.client.{pairing.digest(pvf)[:8]}', names)
        self.assertIn('gm.json', names)
        self.assertIn('## 回滚', (self.backup / 'README.md').read_text(encoding='utf-8'))
        self.assertIn('--skip-prepare', (self.backup / 'runs.log').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
