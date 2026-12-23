"""Exercise startup publication and recovery without touching a live task."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch, call

import skydive_server as s


UNKNOWN = dict(state='unknown', composer=False, ui_access=True, result_store=True,
               draft=False, ready=False, hint='请展开 Control computer。')
IDLE = dict(UNKNOWN, state='idle', composer=True, ready=True)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.cli = Mock(return_value=UNKNOWN)
        self.ui = Mock()
        self.session = s.Session({}, s.Dispatch('digest', self.cli, self.ui))
        sleep = patch.object(s.time, 'sleep')
        self.addCleanup(sleep.stop)
        self.sleep = sleep.start()

    def test_key_publication(self):
        with TemporaryDirectory() as folder, patch.object(s, 'available_port'), patch.object(
                s, 'elevate') as launch, patch.object(s, 'request') as request:
            path = Path(folder).resolve()/'session'
            old, fresh = b'a'*32, b'b'*32
            path.write_bytes(old)
            def queue(key, cmd):
                if not launch.called:
                    raise ConnectionRefusedError()
                if key != fresh:
                    raise ValueError('Server not authenticated')
                return dict(state='queue')
            request.side_effect = queue
            self.sleep.side_effect = lambda _: path.write_bytes(fresh)
            self.assertEqual(s.start(path), 'started')
            self.assertEqual(request.call_args_list, [call(old, 'queue'), call(fresh, 'queue')])
            launch.assert_called_once()

    def test_wrong_proof_after_publication(self):
        with TemporaryDirectory() as folder, patch.object(s, 'available_port'), patch.object(
                s, 'elevate') as launch, patch.object(s, 'request', side_effect=ValueError) as request:
            path = Path(folder)/'session'
            launch.side_effect = lambda *_: path.write_bytes(b'x'*32)
            with self.assertRaisesRegex(SystemExit, 'authentication failed'):
                s.start(path)
            request.assert_called_once()

    def test_reopen_expand_and_submit_once(self):
        self.cli.side_effect = [UNKNOWN, dict(IDLE, composer=False), IDLE,
                                dict(id='ZK123456', state='result', request_matched=True)]
        self.ui.side_effect = ['taskbar_only', 'activated', 'panel_collapsed', 'expanded',
                               'ZK123456 aGVsbG8gZXhhY3Q=', 'posted', 'empty']
        result = self.session.handle('submit hello')
        self.assertEqual(result['state'], 'result')
        self.assertEqual([c.args[1] for c in self.ui.call_args_list],
                         ['inspect', 'activate', 'inspect', 'expand', 'prepare', 'submit', 'finish'])

    def test_collapsed_no_focus_never_resubmits(self):
        self.cli.side_effect = [dict(IDLE, composer=False), IDLE]
        self.ui.side_effect = ['panel_collapsed', 'expanded',
                               'ZK123456 aGVsbG8gZXhhY3Q=', 'no_focus']
        result = self.session.handle('submit hello')
        self.assertEqual(result['state'], 'not_sent')
        self.assertEqual(result['reason'], 'no_focus')
        self.assertIs(result['submitted'], False)
        self.assertIsNone(self.session.pending)
        self.assertEqual([c.args[1] for c in self.ui.call_args_list],
                         ['inspect', 'expand', 'prepare', 'submit'])

    @unittest.skipUnless(s.os.name == 'nt', 'Windows .NET Framework compiler')
    def test_focus_recovery(self):
        base = Path(__file__).resolve().parent
        csc = Path(s.os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        with TemporaryDirectory() as tmp:
            s.subprocess.run([csc, '/nologo', '/out:focus.exe', base/'FocusTests.cs',
                              base/'windows/Focus.cs'], cwd=tmp, check=True)
            s.subprocess.run([Path(tmp)/'focus.exe'], cwd=tmp, check=True)

    def test_wait_observes_prepare_opens(self):
        for mode in ('wait', 'prepare'):
            self.ui.reset_mock()
            self.cli.side_effect = [UNKNOWN, IDLE]
            self.ui.side_effect = ['panel_collapsed', 'expanded']
            self.assertTrue(self.session.handle(mode)['can_submit'])
            self.assertEqual(self.ui.call_count, 1 if mode == 'wait' else 2)

    def test_persistent_unknown(self):
        self.ui.side_effect = lambda _, action, ticket: 'activated' if action == 'activate' else 'taskbar_only'
        with patch.object(s.time, 'monotonic', side_effect=[0, 1, 6]):
            result = self.session.handle('submit hello')
        self.assertFalse(result['submitted'])
        self.assertIn('시작 메뉴', result['hint'])
        self.assertEqual([c.args[1] for c in self.ui.call_args_list], ['inspect','activate','inspect'])

    def test_status_diagnostics(self):
        for reason in ('taskbar_only','panel_collapsed','unrecognized_editor','composer_missing',
                       'ambiguous_controls','incomplete_tree','readonly','desktop_locked'):
            self.ui.return_value = reason
            result = self.session.handle('status')
            self.assertEqual(result['reason'], reason)
            self.assertNotIn('请', result['hint'])
            self.assertFalse(result['can_submit'])
            self.ui.assert_called_with('digest','inspect','-')

    def test_no_mutation(self):
        for change in (dict(draft=True), dict(ui_access=False), dict(result_store=False),
                       dict(state='working'), dict(state='setup_required')):
            self.cli.return_value = dict(UNKNOWN, **change)
            self.assertFalse(self.session.handle('prepare')['can_submit'])
        self.session.pending = 'ZK123456'
        self.cli.return_value = UNKNOWN
        self.assertEqual(self.session.handle('prepare')['reason'], 'blocked')
        self.ui.assert_not_called()

    def test_disconnect(self):
        self.ui.return_value = 'panel_collapsed'
        result = self.session.handle('submit hello', check=lambda: dict(state='disconnected', submitted=False))
        self.assertEqual(result['state'], 'disconnected')
        self.ui.assert_called_once_with('digest','inspect','-')

    def test_draft_appears_during_expand(self):
        self.cli.side_effect = [UNKNOWN, dict(IDLE, draft=True, ready=False)]
        self.ui.side_effect = ['panel_collapsed', 'expanded']
        result = self.session.handle('submit hello')
        self.assertEqual(result['reason'], 'draft_present')
        self.assertFalse(result['submitted'])
        self.assertEqual(self.ui.call_count, 2)

    def test_wait_timeout_and_prepare_failure(self):
        self.ui.side_effect = ['panel_collapsed', 'cannot_expand', 'composer_missing']
        result = self.session.handle('prepare')
        self.assertFalse(result['can_submit'])
        self.assertEqual(result['reason'], 'cannot_expand')
        with patch.object(s.time, 'monotonic', side_effect=[0, 6]):
            result = self.session.handle('wait')
        self.assertFalse(result['can_submit'])
        self.assertEqual(result['reason'], 'composer_missing')

    def test_client_readiness_exit_code(self):
        from argparse import Namespace
        import json
        with TemporaryDirectory() as folder, patch.object(s, 'request') as request, patch('builtins.print') as output:
            path = Path(folder)/'session'
            path.write_bytes(b'x'*32)
            for mode in ('prepare', 'wait'):
                args = Namespace(action=mode, name=None, stdin=False)
                for ok in (False, True):
                    request.return_value = dict(state='idle', ready=True, reason='ready' if ok else 'panel_collapsed',
                                                can_submit=ok)
                    self.assertEqual(s.client(path, args), 0 if ok else 2)
                    self.assertTrue(json.loads(output.call_args.args[0])['authenticated'])
