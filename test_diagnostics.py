"""Synthetic authenticated broker and UI fixtures. No live desktop or session."""
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import secrets
import socket
import subprocess
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

import skydive_server as s


IDLE = dict(state='idle', ready=True, result_store=True, draft=False, composer=True, ui_access=True)


def diagnostic():
    frame = dict(hidden_edits=0, hidden_buttons=0, other_buttons=1, id_only=0, name_only=0,
                 editor=True, value_pattern=True, editor_enabled=True, other_edit=False, send=False,
                 writable=True, draft=False, expand=False, invoke=False, enabled=False,
                 same_root=False, multiple=False, direct=False, background=True, focused=False,
                 diagnosis='editable')
    return dict(reason='observed', input_changed=False, foreground_changed=False,
                focus_changed=False, focus_unknown=False, before=frame)


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'broker.session'
        self.marker = s.diagnostic_marker(self.path)
        self.cli = Mock(return_value=IDLE)
        self.ui = Mock(return_value=json.dumps(diagnostic()))
        self.dispatch = s.Dispatch('candidate', self.cli, self.ui)
        self.session = s.Session({}, self.dispatch, session_path=self.path)

    def test_read_does_not_prepare_write_or_create_ticket(self):
        self.assertEqual(self.session.handle('diagnose')['state'], 'diagnostic')
        self.ui.assert_called_once_with('candidate', 'diagnose', '-')
        self.cli.assert_not_called()
        self.assertFalse(self.session.ids)
        self.assertIsNone(self.session.pending)
        self.assertFalse(self.marker.exists())

    def test_write_unavailable_even_with_idle_desktop(self):
        with patch.object(s, 'request') as request, patch('builtins.print'):
            self.assertEqual(s.client(self.path, Namespace(action='diagnose-write')), 2)
            request.assert_not_called()
        self.assertEqual(self.session.handle('diagnose-write')['reason'], 'write_disabled')
        self.assertEqual(self.session.handle('diagnose-write text')['state'], 'denied')
        self.cli.assert_not_called()
        self.ui.assert_not_called()
        self.assertFalse(self.marker.exists())

    def test_refused_if_pending_or_legacy(self):
        self.session.pending = 'ZK111111'
        for command in s.DIAGNOSTICS:
            self.assertEqual(self.session.handle(command)['state'], 'blocked')
        self.session.pending = None
        self.dispatch.digest = s.LEGACY_ADAPTER
        self.assertEqual(self.session.handle('diagnose')['reason'], 'legacy_adapter')
        self.ui.assert_not_called()

    def test_ignore_untrusted_success_and_text(self):
        for flag in ('input_changed', 'focus_changed', 'foreground_changed', 'focus_unknown'):
            self.ui.return_value = json.dumps(dict(diagnostic(), **{flag: True}))
            self.assertEqual(self.session.handle('diagnose')['state'], 'refused')
        data = diagnostic()
        data['before']['diagnosis'] = 'private'
        for bad in ('private', json.dumps(data), json.dumps(dict(diagnostic(), text='private')),
                    json.dumps(dict(diagnostic(), reason='tested', cleaned=True))):
            self.ui.return_value = bad
            result = self.session.handle('diagnose')
            self.assertEqual(result['state'], 'unconfirmed')
            self.assertNotIn('private', str(result))

    def test_pending_before_attempt_blocks_retry_cleanup_and_restart(self):
        def uncertain():
            self.assertTrue(self.marker.is_file())
            self.assertIsNotNone(self.session.pending)
            return dict(reason='input_resumed', attempted=True, cleaned=False)
        self.dispatch.atomic_probe = Mock(side_effect=uncertain)
        result = self.session.handle('diagnose-write')
        self.assertTrue(result['cleanup_unconfirmed'])
        for cmd in ('diagnose-write', 'restore ZK000001', 'submit new', 'run check-draft',
                    'prepare', 'result ZK000001'):
            self.assertEqual(self.session.handle(cmd)['state'], 'blocked')
        self.dispatch.atomic_probe.assert_called_once()
        self.ui.assert_not_called()
        self.assertEqual(self.session.handle('stop')['state'], 'stopping')
        with self.assertRaises(s.StartupFailure):
            s.Session({}, self.dispatch, session_path=self.path)
        with patch.object(s, 'elevate') as elevate, self.assertRaises(s.StartupFailure):
            try:
                s.start(self.path, discard='ZK000001')
            finally:
                elevate.assert_not_called()
        with patch.object(s, 'adapter') as adapter, self.assertRaises(s.StartupFailure):
            try:
                s.serve(self.path, discard='ZK000001')
            finally:
                adapter.assert_not_called()
        self.assertTrue(self.marker.is_file())

    def test_marker_failure_never_dispatches(self):
        self.dispatch.atomic_probe = Mock()
        with patch.object(s.os, 'fsync', side_effect=OSError):
            self.assertTrue(self.session.handle('diagnose-write')['cleanup_unconfirmed'])
        self.assertTrue(self.marker.exists())
        self.dispatch.atomic_probe.assert_not_called()

    def test_timeout_and_interruption(self):
        for i, failure in enumerate((subprocess.TimeoutExpired('probe', 1), KeyboardInterrupt())):
            path = self.path.with_name(str(i)+'.session')
            session = s.Session({}, self.dispatch, session_path=path)
            self.dispatch.atomic_probe = Mock(side_effect=failure)
            if isinstance(failure, KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    session.handle('diagnose-write')
            else:
                self.assertTrue(session.handle('diagnose-write')['cleanup_unconfirmed'])
            self.assertEqual(session.handle('submit test')['state'], 'blocked')
            self.assertTrue(s.diagnostic_marker(path).exists())

    def test_disconnect_during_probe_keeps_queue_locked(self):
        key = secrets.token_bytes(32)
        entered, release = threading.Event(), threading.Event()
        def delayed():
            entered.set()
            release.wait(5)
            return dict(cleaned=True)
        self.dispatch.atomic_probe = delayed
        with s.Server(self.session, key, ('127.0.0.1', 0)) as server, ThreadPoolExecutor(1) as pool:
            def call(cmd):
                return s.request(key, cmd, server.server_address)
            loop = pool.submit(server.serve_forever, 0.02)
            try:
                with socket.create_connection(server.server_address, timeout=3) as sock, sock.makefile('rb') as stream:
                    nonce, proof = s.line(stream, 131).split(b' ', 1)
                    self.assertEqual(proof, s.sign(key, b'S'+nonce))
                    cmd = b'diagnose-write'
                    sock.sendall(s.sign(key, b'Q'+nonce+cmd)+b' '+cmd+b'\n')
                    self.assertTrue(entered.wait(3))
                    self.assertFalse(call('queue')['accepting'])
                    self.assertEqual(call('submit test')['state'], 'busy')
                release.set()
                with server.changed:
                    self.assertTrue(server.changed.wait_for(lambda: not server.active, 3))
                self.assertFalse(call('queue')['accepting'])
                for cmd in ('diagnose-write', 'restore ZK000001', 'submit another'):
                    self.assertEqual(call(cmd)['state'], 'blocked')
            finally:
                release.set()
                server.shutdown()
                loop.result()
        self.assertTrue(self.marker.exists())
