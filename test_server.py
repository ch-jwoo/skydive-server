import concurrent.futures
from argparse import Namespace
import json
import secrets
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import skydive_server as s


class Tests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.status = dict(ready=True, result_store=True, draft=False)
        self.answer = dict(state='result', id='T1', request_matched=True, text='ok')
        self.session = s.Session({'test': 'hello'}, self.fake)

    def fake(self, *args):
        self.calls.append(args)
        if args == ('status',):
            return self.status
        time.sleep(0.02)
        return self.answer

    def test_dynamic(self):
        task = '한글 "창" & $PATH ; ' + '가'*300
        for bad in ('', 'a\nb', '--help', '😀'*401, ' task', 'task '):
            self.assertEqual(self.session.handle('submit '+bad)['state'], 'invalid_task')
        self.assertFalse(self.calls)
        self.assertTrue(self.session.handle('status')['dynamic'])
        self.assertTrue(self.session.handle('list')['dynamic'])
        self.answer['request_matched'] = False
        self.assertEqual(self.session.handle('submit '+task)['state'], 'unconfirmed')
        self.assertEqual(self.session.handle('submit other')['state'], 'blocked')
        self.assertEqual(self.calls[-1], ('run', task))

    def test_guarded(self):
        from unittest.mock import Mock
        for stage in ('posted', 'not_sent_cleared', 'not_sent_preserved', 'error'):
            ui = Mock(side_effect=['ZK123456 aGVsbG8gZXhhY3Q=', stage, 'no_backup'])
            self.answer['id'] = 'ZK123456'
            invoke = Mock(side_effect=lambda action, *args: {
                'status': self.status, 'result': self.answer,
                'prepare': dict(state='prepared', id='T1', request='exact')
            }[action])
            session = s.Session({}, s.Dispatch('digest', invoke, ui))
            result = session.handle('submit hello')
            self.assertEqual(ui.call_count, 3 if stage == 'posted' else 2)
            ui.assert_any_call('digest', 'submit', 'ZK123456', 'hello exact')
            if stage == 'posted':
                self.assertEqual(result['state'], 'result')
                self.assertEqual(result['draft_cleanup'], 'no_backup')
            elif stage == 'error':
                self.assertEqual(session.handle('submit more')['state'], 'blocked')
            else:
                self.assertEqual(result['state'], 'not_sent')
                self.assertIsNone(session.pending)

    @patch.object(s, 'ADAPTER_SHA256', '2'*64)
    def test_status_identifies_pinned_adapter(self):
        session = s.Session({}, s.Dispatch(s.ADAPTER_SHA256, self.fake, lambda *args: 'invoke'))
        status = session.handle('status')
        self.assertEqual(status['server_version'], '1.4.0')
        self.assertEqual(status['adapter_version'], s.ADAPTER_VERSION)
        session.invoke.digest = 'local-build'
        self.assertNotIn('adapter_version', session.handle('status'))

    def test_draft(self):
        from unittest.mock import Mock
        status = dict(state='idle', composer=True, draft=True, ready=False, ui_access=True, result_store=True)
        self.assertFalse(s.ready(status))
        self.assertFalse(s.ready(dict(status, composer=None), True))
        for change in (dict(state='working'), dict(result_store=False), dict(ui_access=False)):
            self.assertFalse(s.ready(dict(status, **change), True))
        for outcome in ('discarded', 'cleanup_pending'):
            ui = Mock(side_effect=['ZK123456 aGVsbG8gZXhhY3Q=', 'posted', outcome])
            invoke = Mock(side_effect=lambda action, *args: status if action=='status'
                          else dict(self.answer, id='ZK123456'))
            session = s.Session({}, s.Dispatch('digest', invoke, ui))
            self.assertTrue(session.handle('status')['can_submit'])
            result = session.handle('submit hello')
            self.assertEqual(result['draft_cleanup'], outcome)
            ui.assert_called_with('digest', 'complete', 'ZK123456')
            self.assertIsNone(session.pending)
            self.assertEqual(session.handle('restore invalid')['state'], 'denied')

    @unittest.skipUnless(s.os.name == 'nt', 'Windows user protection')
    def test_encrypted_draft(self):
        base = Path(__file__).resolve().parent
        csc = Path(s.os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        with TemporaryDirectory() as tmp:
            s.subprocess.run([csc, '/nologo', '/codepage:65001', '/platform:x64',
                              '/r:System.Security.dll', '/r:System.Web.Extensions.dll',
                              '/out:fixture.exe', base/'DraftTests.cs',
                              *(base/'windows'/name for name in ('Ticket.cs','TaskStore.cs','Draft.cs'))],
                             cwd=tmp, check=True)
            s.subprocess.run([Path(tmp)/'fixture.exe'], cwd=tmp, check=True)

    def test_stdin(self):
        import io
        self.assertEqual(s.read_task(io.BytesIO("제목\r\n".encode())), "제목")
        for text in (b"", b"a\nb", b"x"*801, b"--help", b"\xff"):
            with self.assertRaises(ValueError):
                s.read_task(io.BytesIO(text))

    def test_snapshot(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            s.snapshot(Path(__file__).parent/'windows', folder)
            (folder/'Client.cs').write_bytes(b'changed')
            with self.assertRaises(ValueError):
                s.snapshot(folder, folder)

    @unittest.skipUnless(s.os.name == 'nt', 'Windows key and executable protection')
    def test_windows_files(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp).resolve()/'session'
            s.write_key(path, b'x'*32)
            with self.assertRaises(OSError):
                s.write_key(path, b'y'*32)
            with s.verified(path, s.hashlib.sha256(b'x'*32).hexdigest()):
                with self.assertRaises(OSError):
                    path.write_bytes(b'replaced')
            with self.assertRaises(ValueError):
                with s.verified(path, '0'*64):
                    self.fail()

    def test_gate(self):
        for cmd in ('run test; cmd', 'run --help', 'result T1', 'powershell', 'run other'):
            self.assertIn(self.session.handle(cmd)['state'], ('denied', 'unknown_ticket'))
        self.assertFalse(self.calls)
        self.status['draft'] = True
        self.assertEqual(self.session.handle('run test')['state'], 'not_ready')
        self.assertEqual(self.calls, [('status',)])
        for task in ('-flag', 'hello\nx', '😀'*401, ' bad'):
            self.assertFalse(s.valid_task(task))

    def test_latch(self):
        self.answer['request_matched'] = False
        self.assertEqual(self.session.handle('run test')['state'], 'unconfirmed')
        self.assertEqual(self.session.handle('run test')['state'], 'blocked')
        self.answer['request_matched'] = True
        self.session.handle('result T1')
        self.assertIsNone(self.session.pending)
        self.assertEqual(self.calls.count(('run', 'hello')), 1)

    def test_offline_probes(self):
        with TemporaryDirectory() as tmp, patch.object(s, 'start') as start, patch.object(
                s, 'request') as request, patch('builtins.print') as output:
            path = Path(tmp)/'session'
            args = Namespace(name=None, stdin=False, discard=None, idle_seconds=3600)
            for action in ('status', 'list'):
                args.action = action
                path.unlink(missing_ok=True)
                for reason in ('No session key', 'Connection refused'):
                    request.side_effect = ConnectionRefusedError()
                    self.assertEqual(s.client(path, args), 2)
                    reply = json.loads(output.call_args.args[0])
                    self.assertEqual(reply['state'], 'offline')
                    self.assertIn(reason, reply['hint'])
                    self.assertEqual(reply['reason'], 'missing_session_key' if not path.exists() else 'connection_refused')
                    self.assertFalse(reply['can_submit'])
                    path.write_bytes(bytes(32))
                for error in (TimeoutError, ValueError):
                    request.side_effect = error()
                    with self.assertRaises(error):
                        s.client(path, args)
            start.assert_not_called()
            request.side_effect = ConnectionRefusedError()
            for action in ('submit', 'start'):
                args.action = action
                request.reset_mock()
                with self.assertRaises(ConnectionRefusedError):
                    s.client(path, args)
                request.assert_called_once()
            start.assert_called_once()

    def test_probe_denied(self):
        with patch.object(s, 'start') as start, patch.object(s, 'request') as request, patch(
                'builtins.print') as output, patch.object(Path, 'read_bytes') as read:
            error = PermissionError('private path')
            for action in ('status', 'list'):
                args = Namespace(action=action, name=None, stdin=False)
                for stage in ('session_file', 'broker_request'):
                    request.reset_mock()
                    request.side_effect = error
                    read.side_effect = error if stage == 'session_file' else None
                    read.return_value = bytes(32)
                    self.assertEqual(s.client(Path('session'), args), 1)
                    raw = output.call_args.args[0]
                    self.assertNotIn('private path', raw)
                    reply = json.loads(raw)
                    self.assertEqual(reply['stage'], stage)
                    self.assertEqual(reply['state'], 'access_denied')
                    self.assertFalse(reply['can_submit'])
                    self.assertFalse(reply['authenticated'])
                    self.assertEqual(request.call_count, int(stage == 'broker_request'))
            args.action, args.name = 'submit', 'test'
            with self.assertRaises(PermissionError):
                s.client(Path('session'), args)
            start.assert_not_called()

    def test_adapter_checks(self):
        with TemporaryDirectory() as tmp, patch.dict(s.os.environ, {
                'ProgramFiles(x86)': tmp, 'WINDIR': tmp}), patch.object(
                s, 'request') as request, patch('builtins.print') as output:
            home = Path(tmp)
            key = home/'session'
            key.write_bytes(bytes(32))
            args = Namespace(action='status', name=None, stdin=False)
            request.return_value = dict(state='idle', reason='adapter_missing', can_submit=False)
            s.client(key, args)
            reply = json.loads(output.call_args.args[0])
            self.assertTrue(reply['authenticated'])
            self.assertFalse(reply['can_submit'])
            self.assertEqual(reply['reason'], 'adapter_missing')
            self.assertEqual(reply['client_adapter_checks'], dict(
                build_script=True, tlbimp_x64=False, framework64_csc=False, ui_automation_core=False))
            for relative in ('Microsoft SDKs/Windows/v10.0A/bin/NETFX 4.8 Tools/x64/TlbImp.exe',
                             'Microsoft.NET/Framework64/v4.0.30319/csc.exe', 'System32/UIAutomationCore.dll'):
                tool = home/relative
                tool.parent.mkdir(parents=True)
                tool.touch()
            self.assertTrue(all(s.adapter_checks().values()))
            request.assert_called_once_with(bytes(32), 'status')

    def test_clients_do_not_elevate(self):
        with patch.object(s, 'elevate') as launch:
            for command in ('status', 'list', 'run unknown', 'run test', 'result T1', 'stop'):
                self.session.handle(command)
            launch.assert_not_called()
        script = Path(__file__).with_name('wsl-client.sh').read_text().lower()
        self.assertNotIn('pwsh', script)
        self.assertNotIn('powershell', script)
        self.assertNotIn('runas', script)

    @patch.object(s, 'available_port')
    @patch.object(s, 'request', return_value={'state':'queue'})
    def test_start(self, request, port):
        with TemporaryDirectory() as tmp, patch.object(s, 'elevate') as launch:
            path = Path(tmp).resolve()/'key'
            launch.side_effect = lambda discard, idle, activity, package, local: path.write_bytes(secrets.token_bytes(32))
            self.assertEqual(s.start(path), 'started')
            self.assertEqual(s.start(path), 'already_running')
            with self.assertRaises(SystemExit):
                s.start(path, discard='ZK123456')
            launch.assert_called_once()
            path.unlink()
            launch.side_effect = SystemExit('declined')
            with self.assertRaises(SystemExit):
                s.start(path)
            self.assertFalse(path.exists())

    def test_launch_failure_report(self):
        with TemporaryDirectory() as tmp, patch.dict(s.os.environ, LOCALAPPDATA=tmp), patch.object(
                s, 'resolve_adapter', return_value='a'*64), patch.object(s, 'available_port'), patch.object(
                s.ctypes, 'WinDLL', create=True) as lib, patch.object(
                s.ctypes, 'set_last_error', create=True) as clear, patch.object(
                s.ctypes, 'get_last_error', create=True) as last, patch('builtins.print') as output:
            path = Path(tmp)/'session'
            args = Namespace(action='start', discard=None, idle_seconds=3600)
            launch = lib.return_value.ShellExecuteW
            for code, error, reason in ((5, 1223, 'elevation_cancelled'), (5, 0, 'access_denied'),
                                        (2, 2, 'launch_failed'), (0, 0, 'launch_failed')):
                launch.reset_mock()
                clear.reset_mock()
                launch.return_value = code
                last.return_value = error
                self.assertEqual(s.client(path, args), 1)
                reply = json.loads(output.call_args.args[0])
                self.assertEqual(reply['state'], 'start_failed')
                self.assertEqual(reply['reason'], reason)
                self.assertEqual(reply['winerror'], error or None)
                self.assertNotIn(tmp, str(reply))
                clear.assert_called_once_with(0)
                launch.assert_called_once()
                self.assertFalse(path.exists())

    def test_unconfirmed_start(self):
        with TemporaryDirectory() as tmp, patch.object(s, 'available_port'), patch.object(
                s, 'elevate') as launch, patch.object(s.time, 'sleep'):
            with self.assertRaises(s.StartupFailure) as failure:
                s.start(Path(tmp)/'session')
            self.assertEqual(failure.exception.details['reason'], 'startup_unconfirmed')
            launch.assert_called_once()

    def test_start_recovery(self):
        with TemporaryDirectory() as tmp, patch.object(s, 'elevate') as launch, patch.object(
                s, 'request') as probe, patch.object(s, 'available_port') as port:
            path = Path(tmp).resolve()/'session'
            old = secrets.token_bytes(32)
            path.write_bytes(old)
            with s.startup_lock(path), self.assertRaisesRegex(SystemExit, 'in progress'):
                s.start(path)
            for error in (ValueError(), TimeoutError()):
                probe.side_effect = error
                with self.assertRaisesRegex(SystemExit, 'authenticate'):
                    s.start(path)
            probe.side_effect = ConnectionRefusedError()
            port.side_effect = SystemExit('Port occupied')
            with self.assertRaisesRegex(SystemExit, 'Port occupied'):
                s.start(path)
            launch.assert_not_called()
            self.assertEqual(path.read_bytes(), old)
            port.side_effect = None
            probe.side_effect = [ConnectionRefusedError(), {'state':'queue'}]
            launch.side_effect = lambda *_: path.write_bytes(secrets.token_bytes(32))
            self.assertEqual(s.start(path), 'started')
            launch.assert_called_once()
            self.assertTrue(all(c.args[1] == 'queue' for c in probe.call_args_list))

    def test_replace_after_binding(self):
        with TemporaryDirectory() as tmp, patch.object(s, 'Server') as server, patch.object(
                s, 'write_key', side_effect=lambda p,k: p.write_bytes(k)):
            path = Path(tmp).resolve()/'session'
            old = secrets.token_bytes(32)
            path.write_bytes(old)
            server.side_effect = OSError()
            with self.assertRaises(OSError):
                s.serve(path, background=True)
            self.assertEqual(path.read_bytes(), old)
            server.side_effect = None
            def finish(idle):
                self.assertEqual(idle, 0)
                self.assertNotEqual(path.read_bytes(), old)
                return True
            server.return_value.__enter__.return_value.expired.side_effect = finish
            server.return_value.__enter__.return_value.idle_expired = False
            with patch.object(s, 'watch_exit', side_effect=OSError):
                s.serve(path, background=True)
            self.assertFalse(path.exists())
            log, = path.parent.glob("skydive-server-*.log")
            events = log.read_text()
            self.assertIn("idle_seconds=0", events)
            self.assertIn("exit stop", events)
            if s.os.name == 'nt':
                self.assertIn('watcher unavailable error=OSError', events)

    @unittest.skipUnless(s.os.name == 'nt', 'Windows process handles')
    def test_exit_watcher(self):
        for forced in (False, True):
            with self.subTest(forced=forced), TemporaryDirectory() as tmp:
                script = """
import os, sys, skydive_server as s
with s.lifecycle_log(s.Path(sys.argv[1]), 0, watch=True) as record:
    if sys.argv[2] == 'True':
        os._exit(37)
    record('exit stop')
"""
                child = s.subprocess.run([s.sys.executable, '-B', '-c', script,
                                          str(Path(tmp)/'session'), str(forced)],
                                         cwd=Path(s.__file__).parent, timeout=10)
                code = 37 if forced else 0
                self.assertEqual(child.returncode, code)
                log = next(Path(tmp).glob('*.log'))
                for _ in range(100):
                    content = log.read_text()
                    if 'process_exit' in content:
                        try:
                            log.unlink()  # Wait for the watcher to close stdout.
                            break
                        except PermissionError:
                            pass
                    time.sleep(0.05)
                self.assertIn('watcher pid=', content)
                self.assertEqual('exit stop' in content, not forced)
                self.assertTrue(content.rstrip().endswith(
                    f'process_exit code={code} hex=0x{code:08X}'), content)

    @unittest.skipUnless(s.os.name == 'nt', 'Windows job isolation')
    def test_background_launch(self):
        for marker, denied in [('initial', False), ('initial', True), ('detached', False)]:
            argv = ['-c', 'server', 'digest', 'profile', marker, '--idle-seconds', '60']
            with patch.object(s.sys, 'argv', argv), patch.object(s, 'job_state', return_value='yes'), \
                    patch.object(s, 'launch_mode', 'direct'), patch.object(s, 'main') as main, \
                    patch.object(s.subprocess, 'Popen') as spawn:
                if denied:
                    spawn.side_effect = s.ctypes.WinError(5)
                s.launch_background()
                if marker == 'initial':
                    spawn.assert_called_once()
                    self.assertEqual(spawn.call_args.args[0][4:], [
                        s.BACKGROUND_LOADER, 'server', 'digest', 'profile', 'detached',
                        '--idle-seconds', '60'])
                    self.assertTrue(spawn.call_args.kwargs['creationflags'] &
                                    s.subprocess.CREATE_BREAKAWAY_FROM_JOB)
                    if not denied:
                        main.assert_not_called()
                        continue
                    self.assertEqual(s.launch_mode, 'fallback_5')
                else:
                    spawn.assert_not_called()
                main.assert_called_once()
                self.assertEqual(s.sys.argv, ['server', 'background', '--idle-seconds', '60'])

    def test_log_retention(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            unrelated = folder / 'skydive-server-user.log'
            unrelated.touch()
            for _ in range(s.MAX_RUN_LOGS + 3):
                with s.lifecycle_log(folder / 'session', 0) as record:
                    record('exit stop')
            runs = set(folder.glob('*.log')) - {unrelated}
            self.assertTrue(unrelated.exists())
            self.assertEqual(len(runs), s.MAX_RUN_LOGS)
            self.assertTrue(all(item.stat().st_size <= 512 for item in runs))

    @unittest.skipUnless(s.os.name == 'nt', 'Windows launch arguments')
    def test_windows_args(self):
        with patch.object(s, 'resolve_adapter', return_value='a'*64), patch.object(s.ctypes, 'WinDLL') as lib:
            launch = lib.return_value.ShellExecuteW
            launch.return_value = 33
            s.elevate()
            _, verb, exe, params, cwd, show = launch.call_args.args
            self.assertEqual((verb, show), ('runas', 0))
            self.assertEqual(Path(exe).parent, Path(cwd))
            self.assertNotIn('--job', params)
            self.assertIn('-I -S -c', params)
            launch.return_value = 5
            with self.assertRaises(SystemExit):
                s.elevate()

    def test_transport(self):
        key = secrets.token_bytes(32)
        with s.Server(self.session, key, ('127.0.0.1', 0)) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                addr = server.server_address
                with self.assertRaises((ValueError, OSError)):
                    s.request(b'wrong', 'run test', addr)
                self.assertFalse(self.calls)
                with concurrent.futures.ThreadPoolExecutor(3) as workers:
                    jobs = [workers.submit(s.request, key, 'run test', addr) for _ in range(3)]
                    self.assertEqual([j.result()['text'] for j in jobs], ['ok']*3)
                self.assertEqual(self.calls, [('status',), ('run', 'hello')]*3)
                task = '한글' * 400
                self.assertEqual(s.request(key, 'submit '+task, addr)['text'], 'ok')
                self.assertEqual(self.calls[-1], ('run', task))
                self.assertEqual(s.request(key, 'stop', addr)['state'], 'stopping')
                self.assertTrue(self.session.stopping)
            finally:
                server.shutdown()
                thread.join()


if __name__ == '__main__':
    unittest.main()
