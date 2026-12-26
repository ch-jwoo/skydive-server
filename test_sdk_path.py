"""Candidate builds may opt in to one verified, isolated SDK tool."""
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import release_adapter
import skydive_server as server
from windows import build


class SdkPathTests(unittest.TestCase):
    def test_default_path_is_unchanged(self):
        with patch.dict(os.environ, {'ProgramFiles(x86)': 'programs'}):
            self.assertEqual(build.importer(None, None),
                             Path('programs/Microsoft SDKs/Windows/v10.0A/bin/NETFX 4.8 Tools/x64/TlbImp.exe'))

    def test_reject_relative_and_unverified_tools(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            sdk = folder/'sdk'
            sdk.mkdir()
            (sdk/'TlbImp.exe').write_bytes(b'wrong')
            with self.assertRaises(ValueError):
                build.importer(Path('relative'), folder)
            with self.assertRaises(ValueError):
                build.importer(sdk, folder)
            self.assertFalse((folder/'TlbImp.exe').exists())

    def test_stage_only_verified_bytes(self):
        with TemporaryDirectory() as tmp:
            sdk = Path(tmp)
            target = sdk/'private'
            target.mkdir()
            tool = sdk/'TlbImp.exe'
            tool.write_bytes(b'fixture')
            (sdk/'TlbImp.exe.config').write_bytes(b'not trusted')
            with patch.object(build, 'TLBIMP_48_X64', hashlib.sha256(b'fixture').hexdigest()):
                staged = build.importer(sdk, target)
                tool.write_bytes(b'changed')
                self.assertEqual(list(target.iterdir()), [staged])
                self.assertEqual(staged.read_bytes(), b'fixture')

    def test_candidate_path_reaches_only_snapshot_builder(self):
        src = Path(__file__).resolve().parent/'windows'
        sdk = src/'test sdk'
        with patch.object(server.subprocess, 'check_output', return_value=b'0'*64) as call:
            server.build_digest()
            self.assertNotIn('--sdk-dir', call.call_args.args[0])
            with patch.object(release_adapter.server, 'check_adapter_host'), \
                    patch.object(server.sys, 'argv', ['release_adapter.py', '--sdk-dir', str(sdk)]), \
                    patch.object(server, 'adapter_path', side_effect=StopIteration), \
                    self.assertRaises(StopIteration):
                release_adapter.main()
            args = call.call_args.args[0]
            self.assertEqual(args[-2:], ['--sdk-dir', str(sdk)])
            self.assertEqual(Path(args[2]).name, 'build.py')
            self.assertNotEqual(Path(args[2]).parent, src)
