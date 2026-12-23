import argparse
import hashlib
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import zipfile
from unittest.mock import patch

import release_adapter
import skydive_server as s


@contextmanager
def check_bytes(path, digest):
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError
    yield


class AdapterTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.binary = b'MZ' + bytes(58) + (64).to_bytes(4, 'little') + b'PE\0\0\x64\x86'
        self.digest = hashlib.sha256(self.binary).hexdigest()
        self.archive, self.checksum = release_adapter.package_adapter(
            self.root/'candidate', self.binary, self.digest)
        for context in (patch.dict(os.environ, LOCALAPPDATA=str(self.root)),
                        patch.object(s, 'check_adapter_host'),
                        patch.object(s, 'PACKAGE_SHA256', self.checksum),
                        patch.object(s, 'ADAPTER_SHA256', self.digest)):
            context.start()
            self.addCleanup(context.stop)
        if os.name != 'nt':
            context = patch.object(s, 'verified', check_bytes)
            context.start()
            self.addCleanup(context.stop)
        self.target = s.adapter_path(self.digest)

    def failure(self, reason, **kwargs):
        with self.assertRaises(s.StartupFailure) as caught:
            s.resolve_adapter(**kwargs)
        self.assertEqual(caught.exception.details['reason'], reason)

    def test_offline_install_repair_and_reuse(self):
        with patch.object(s, 'build_adapter') as build, patch.object(s.socket, 'create_connection') as net:
            self.failure('adapter_missing')
            args = argparse.Namespace(action='install-adapter', install_from=self.archive)
            with patch('builtins.print'), patch.object(s, 'elevate') as launch:
                self.assertEqual(s.client(self.root/'session', args), 0)
                launch.assert_not_called()
            with patch.object(os, 'replace') as replace:
                self.assertEqual(s.resolve_adapter(self.archive), self.digest)
                replace.assert_not_called()
            self.target.write_bytes(b'corrupt')
            self.failure('adapter_invalid')
            with patch.object(os, 'replace', side_effect=PermissionError):
                self.failure('access_denied', package=self.archive)
            self.assertEqual(self.target.read_bytes(), b'corrupt')
            s.resolve_adapter(self.archive)
            self.archive.unlink()
            self.assertEqual(s.resolve_adapter(), self.digest)
            self.assertEqual(self.target.read_bytes(), self.binary)
            build.assert_not_called()
            net.assert_not_called()

    def test_invalid_release_never_elevates(self):
        with patch.object(s.ctypes, 'WinDLL', create=True) as lib:
            with patch.object(s, 'PACKAGE_SHA256', None):
                self.failure('adapter_unpinned', package=self.archive)
            with patch.object(s, 'ADAPTER_VERSION', '2.0.0'):
                self.failure('adapter_incompatible', package=self.archive)
            with patch.object(s, 'INPUTS', {}):
                self.failure('adapter_incompatible', package=self.archive)
            with patch.object(s, 'ADAPTER_SHA256', '0'*64):
                self.failure('adapter_incompatible', package=self.archive)
            self.archive.write_bytes(self.archive.read_bytes()+b'changed')
            with self.assertRaises(s.StartupFailure) as caught:
                s.elevate(package=self.archive)
            self.assertEqual(caught.exception.details['reason'], 'package_invalid')
            lib.assert_not_called()
        self.assertFalse(self.target.exists())

    def test_combined_start_checks_existing_session_first(self):
        path = self.root/'session'
        with patch.object(s, 'available_port'), patch.object(s, 'request', return_value={'state':'queue'}), \
                patch.object(s.ctypes, 'WinDLL', create=True) as lib, \
                patch.object(s.ctypes, 'set_last_error', create=True):
            launch = lib.return_value.ShellExecuteW
            def approve(*args):
                self.assertIn('--adapter '+self.digest, args[3])
                self.assertNotIn(str(self.archive), args[3])
                self.assertEqual(self.target.read_bytes(), self.binary)
                path.write_bytes(b'x'*32)
                return 33
            launch.side_effect = approve
            # On Windows verified uses the real kernel library outside this mock.
            with patch.object(s, 'verified', check_bytes):
                self.assertEqual(s.start(path, package=self.archive), 'started')
                self.archive.unlink()
                self.assertEqual(s.start(path, package=self.archive), 'already_running')
            launch.assert_called_once()

    def test_local_build_is_explicit(self):
        with patch.object(s, 'sdk_available', return_value=False), patch.object(s, 'build_adapter') as build:
            self.failure('sdk_missing', local=True)
            self.failure('adapter_missing')
            build.assert_not_called()
            with patch.object(s, 'sdk_available', return_value=True):
                self.target.parent.mkdir()
                self.target.write_bytes(self.binary)
                build.return_value = b'compiler warning\r\n'+self.digest.encode()+b'\r\n'
                self.assertEqual(s.resolve_adapter(local=True), self.digest)
                build.assert_called_once()

    def test_repacked_archive_cannot_override_executable_pin(self):
        with zipfile.ZipFile(self.archive) as archive:
            contents = {name: archive.read(name) for name in archive.namelist()}
        for index, changes in enumerate(({'adapter.exe': b'changed'}, {'../bad': b'unsafe'})):
            candidate = self.root/f'{index}.zip'
            with zipfile.ZipFile(candidate, 'w') as archive:
                for name, data in (contents | changes).items():
                    archive.writestr(name, data)
            with patch.object(s, 'PACKAGE_SHA256', hashlib.sha256(candidate.read_bytes()).hexdigest()):
                self.failure('package_invalid', package=candidate)
        self.assertFalse(self.target.exists())
        self.assertFalse((self.root/'bad').exists())

    def test_options_cannot_prepare_implicitly(self):
        for args in (['status', '--install-from', 'file.zip'], ['install-adapter'],
                     ['start', '--build-local', '--install-from', 'file.zip'],
                     ['status', '--build-local']):
            with patch.object(s.sys, 'argv', ['server', *args]), patch.object(s.sys, 'stderr'), \
                    patch.object(s, 'resolve_adapter') as resolve, self.assertRaises(SystemExit) as caught:
                s.main()
            self.assertEqual(caught.exception.code, 2)
            resolve.assert_not_called()

    def test_reject_wrong_machine_or_output(self):
        for data in (b'broken', self.binary[:-2]+b'\x4c\x01'):
            with self.assertRaises(ValueError):
                release_adapter.package_adapter(self.root, data, hashlib.sha256(data).hexdigest())
        with self.assertRaises(ValueError):
            release_adapter.package_adapter(self.root, self.binary, '0'*64)
