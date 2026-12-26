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
                         ['inspect', 'activate', 'inspect', 'expand', 'prepare', 'submit', 'complete'])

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

    @unittest.skipUnless(s.os.name == 'nt', 'Windows .NET Framework compiler')
    def test_isolated_editor_replacement(self):
        base = Path(__file__).resolve().parent
        csc = Path(s.os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        with TemporaryDirectory() as tmp:
            s.subprocess.run([csc, '/nologo', '/codepage:65001', '/platform:x64',
                              '/r:System.Security.dll', '/r:System.Web.Extensions.dll',
                              '/out:editor.exe', base/'EditorTests.cs', base/'DiagnosticTests.cs',
                              *(base/'windows'/name for name in
                                ('Client.cs', 'Diagnostics.cs', 'Focus.cs', 'Draft.cs', 'Ticket.cs', 'TaskStore.cs'))],
                             cwd=tmp, check=True)
            outcome = s.subprocess.check_output([Path(tmp)/'editor.exe'], cwd=tmp)
            visible, collapsed, moved, active, unknown, summary = outcome.splitlines()
            def read(frame):
                return s.Dispatch('fixture', ui=lambda *args: frame.decode('ascii')).diagnose()
            report = read(visible)
            self.assertEqual(report['state'], 'diagnostic')
            self.assertTrue(report['before']['direct'])
            self.assertTrue(report['before']['draft'])
            self.assertNotIn(b'previous draft', outcome)
            self.assertEqual(read(collapsed)['before']['hidden_edits'], 1)
            self.assertEqual(read(collapsed)['before']['diagnosis'], 'panel_collapsed')
            for data, reason in ((moved, 'focus_unstable'), (active, 'input_resumed'),
                                 (unknown, 'focus_unstable')):
                self.assertEqual(read(data)['state'], 'refused')
                self.assertEqual(read(data)['reason'], reason)
            self.assertEqual(summary, b'idle_posts=1 background_invokes=1 background_focus=0 resumed_writes=0 uncertain_retries=0')

    def test_wait_observes_prepare_opens(self):
        for mode in ('wait', 'prepare'):
            self.ui.reset_mock()
            self.cli.side_effect = [UNKNOWN, IDLE]
            self.ui.side_effect = ['panel_collapsed', 'expanded']
            self.assertTrue(self.session.handle(mode)['can_submit'])
            self.assertEqual(self.ui.call_count, 1 if mode == 'wait' else 2)

    def test_typing_blocks_expansion_before_ticket(self):
        self.ui.side_effect = ['panel_collapsed', 'user_active']
        result = self.session.handle('submit hello')
        self.assertFalse(result['submitted'])
        self.assertEqual(result['reason'], 'user_active')
        self.assertEqual(self.ui.call_count, 2)

    def test_previous_window_scoped_to_job(self):
        self.cli.side_effect = [UNKNOWN, IDLE, IDLE]
        self.ui.side_effect = ['panel_collapsed', 'expanded 123 42 456',
                               'ZK123456 aGVsbG8gZXhhY3Q=', 'user_active',
                               'ZK654321 aGVsbG8gZXhhY3Q=', 'no_focus']
        first = self.session.handle('submit hello')
        self.assertFalse(first['submitted'])
        self.assertEqual(self.ui.call_args.kwargs['previous'], ('123','42','456'))
        self.assertNotIn('456', first['hint'])
        self.session.handle('submit hello')
        self.assertFalse(self.ui.call_args.kwargs)

    def test_persistent_unknown(self):
        self.ui.side_effect = lambda _, action, ticket: 'activated' if action == 'activate' else 'taskbar_only'
        with patch.object(s.time, 'monotonic', side_effect=[0, 0, 1, 6]):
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

    def test_saved_draft_on_collapsed_panel(self):
        collapsed = dict(IDLE, composer=False, draft=True, ready=False)
        self.cli.side_effect = [collapsed, collapsed, dict(IDLE, draft=True, ready=False)]
        self.ui.side_effect = ['panel_collapsed', 'panel_collapsed', 'expanded']
        self.assertEqual(self.session.handle('status')['reason'], 'panel_collapsed')
        self.assertEqual(self.ui.call_count, 1)
        self.assertTrue(self.session.handle('prepare')['can_submit'])
        self.assertEqual([c.args[1] for c in self.ui.call_args_list], ['inspect', 'inspect', 'expand'])
        self.assertEqual(s.diagnosis(collapsed, False), 'draft_present')
        self.assertEqual(s.diagnosis(dict(collapsed, state='active'), True), 'busy')

    def test_revealed_draft_is_replaced_once(self):
        self.cli.side_effect = [dict(IDLE, composer=False, draft=True, ready=False),
                                dict(IDLE, draft=True, ready=False), dict(id='ZK123456', state='result', request_matched=True)]
        self.ui.side_effect = ['panel_collapsed', 'expanded', 'ZK123456 aGVsbG8gZXhhY3Q=',
                               'posted', 'discarded']
        result = self.session.handle('submit hello')
        self.assertEqual(result['draft_cleanup'], 'discarded')
        self.assertEqual(self.ui.call_args_list, [
            call('digest', 'inspect', '-'), call('digest', 'expand', '-'),
            call('digest', 'prepare', '-', 'hello'),
            call('digest', 'submit', 'ZK123456', 'hello exact'),
            call('digest', 'complete', 'ZK123456')])

    def test_revealed_draft_diagnostics_never_write(self):
        draft = dict(IDLE, draft=True, ready=False)
        self.cli.side_effect = [UNKNOWN, draft, draft, draft]
        self.ui.side_effect = ['panel_collapsed', 'expanded']
        for mode in ('prepare', 'status', 'wait'):
            result = self.session.handle(mode)
            self.assertTrue(result['draft'])
            self.assertTrue(result['can_submit'])
        self.assertEqual(self.ui.call_args_list, [call('digest', 'inspect', '-'),
                                                call('digest', 'expand', '-')])

    def test_revealed_draft_busy_or_changed(self):
        draft = dict(IDLE, draft=True, ready=False)
        self.cli.side_effect = [UNKNOWN, dict(draft, state='working'), UNKNOWN, draft]
        self.ui.side_effect = ['panel_collapsed', 'expanded', 'panel_collapsed', 'expanded',
                               'ZK123456 aGVsbG8gZXhhY3Q=', 'draft_changed']
        busy = self.session.handle('submit hello')
        self.assertEqual(busy['reason'], 'busy')
        self.assertFalse(busy['submitted'])
        self.assertEqual(self.ui.call_count, 2)
        changed = self.session.handle('submit hello')
        self.assertEqual(changed['reason'], 'draft_changed')
        self.assertFalse(changed['submitted'])
        self.assertEqual(self.ui.call_count, 6)

    def test_editor_refusals_do_not_retry_or_restore(self):
        for stage in ('editor_busy', 'editor_collapsed', 'editor_replaced',
                      'editor_unavailable', 'draft_text_changed', 'draft_changed'):
            with self.subTest(stage=stage):
                self.ui.reset_mock()
                self.cli.side_effect = [dict(IDLE, draft=True, ready=False)]
                self.ui.side_effect = ['ZK123456 aGVsbG8gZXhhY3Q=', stage]
                reply = self.session.handle('submit hello')
                self.assertEqual(reply['state'], 'not_sent')
                self.assertEqual(reply['reason'], stage)
                self.assertFalse(reply['submitted'])
                self.assertEqual(reply['hint'], s.EDITOR_REFUSALS[stage])
                self.assertNotIn('hello', str(reply))
                self.assertIsNone(self.session.pending)
                self.assertEqual([c.args[1] for c in self.ui.call_args_list], ['prepare', 'submit'])

    def test_revealed_draft_uncertain_latches_ticket(self):
        self.cli.side_effect = [UNKNOWN, dict(IDLE, draft=True, ready=False)]
        self.ui.side_effect = ['panel_collapsed', 'expanded', 'ZK123456 aGVsbG8gZXhhY3Q=', OSError()]
        self.assertEqual(self.session.handle('submit hello')['state'], 'unconfirmed')
        self.assertEqual(self.session.handle('submit another'), dict(state='blocked', id='ZK123456'))
        self.assertEqual(self.ui.call_count, 4)

    def test_late_success_discards_only_once_without_restoring_new_input(self):
        ticket = 'ZK123456'
        matched = dict(id=ticket, state='result', request_matched=True)
        self.cli.side_effect = [dict(IDLE, draft=True, ready=False),
                                dict(matched, request_matched=False), matched.copy(), matched.copy()]
        editor = ['old draft']
        def adapter(digest, action, name, text=None):
            if action == 'prepare':
                return 'ZK123456 aGVsbG8gZXhhY3Q='
            if action == 'submit':
                self.assertEqual(text, 'hello exact')
                editor[0] = 'newer user input'
                return 'posted'
            self.assertEqual(action, 'complete')
            return 'discarded'
        self.ui.side_effect = adapter
        self.assertEqual(self.session.handle('submit hello')['state'], 'unconfirmed')
        self.assertEqual(self.ui.call_count, 2)
        self.assertEqual(self.session.handle('submit another')['state'], 'blocked')
        self.assertEqual(self.session.handle('result '+ticket)['draft_cleanup'], 'discarded')
        self.assertNotIn('draft_cleanup', self.session.handle('result '+ticket))
        self.assertEqual(editor[0], 'newer user input')
        self.assertEqual([c.args[1] for c in self.ui.call_args_list], ['prepare', 'submit', 'complete'])

    def test_failed_submission_keeps_recovery_path(self):
        self.cli.side_effect = [dict(IDLE, draft=True, ready=False),
                                dict(id='ZK123456', state='failed', request_matched=True)]
        self.ui.side_effect = ['ZK123456 aGVsbG8gZXhhY3Q=', 'posted', 'restore_pending']
        self.assertEqual(self.session.handle('submit hello')['draft_cleanup'], 'restore_pending')
        self.ui.assert_called_with('digest', 'finish', 'ZK123456')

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
