"""Exercise real authenticated connections with a synthetic desktop."""
from concurrent.futures import ThreadPoolExecutor
import secrets
import threading
import time
import unittest
from unittest.mock import patch

import skydive_server as s


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.entered = threading.Event()
        self.release = threading.Event()
        self.key = secrets.token_bytes(32)
        self.session = s.Session({}, self.desktop)
        self.server = s.Server(self.session, self.key, ('127.0.0.1', 0))
        self.pool = ThreadPoolExecutor(8)
        self.loop = self.pool.submit(self.server.serve_forever, 0.02)

    def tearDown(self):
        self.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.pool.shutdown()
        self.loop.result()

    def desktop(self, action, task=''):
        if action == 'status':
            return dict(state="idle", ready=True, result_store=True, draft=False)
        self.calls.append((action, task))
        if task == 'first':
            self.entered.set()
            if not self.release.wait(8):
                raise TimeoutError()
        if task == 'uncertain' and action == 'run':
            return dict(id='late', state='timeout')
        return dict(id=task, text=task, request_matched=True, state='result')

    def call(self, cmd):
        return s.request(self.key, cmd, self.server.server_address)

    def hold(self):
        req = self.pool.submit(self.call, 'submit first')
        self.assertTrue(self.entered.wait(3))
        return req

    def wait_count(self, count):
        limit = time.monotonic()+3
        while self.call('queue')['queued'] != count:
            if time.monotonic()>limit:
                self.fail('wrong queue depth')
            time.sleep(0.02)

    def test_authenticated_recovery_then_uncertain_delivery(self):
        stages = []
        def desktop(action, *args):
            self.assertEqual(action, 'status')
            opened = 'activate' in stages
            return dict(state='idle' if opened else 'unknown', composer=opened, ready=opened,
                        result_store=True, draft=False, ui_access=True)
        def ui(digest, action, *args):
            stages.append(action)
            return dict(inspect='taskbar_only', activate='activated',
                        prepare='ZK123456 aGVsbG8gZXhhY3Q=', submit='error')[action]
        self.server.session = s.Session({}, s.Dispatch('digest', desktop, ui))
        self.assertEqual(self.call('status')['reason'], 'taskbar_only')
        self.assertEqual(self.call('submit hello')['state'], 'unconfirmed')
        self.assertEqual(self.call('prepare')['reason'], 'blocked')
        self.assertEqual(self.call('submit hello')['state'], 'blocked')
        self.assertEqual(stages, ['inspect', 'inspect', 'activate', 'prepare', 'submit'])

    def test_wait_observes_running_job_without_submitting(self):
        first = self.hold()
        self.assertFalse(self.call('prepare')['can_submit'])
        observer = self.pool.submit(self.call, 'wait')
        self.release.set()
        first.result()
        self.assertTrue(observer.result()['can_submit'])
        self.assertEqual(self.calls, [('run', 'first')])

    def test_fifo_and_routing(self):
        first = self.hold()
        second = self.pool.submit(self.call, 'submit second')
        self.wait_count(1)
        third = self.pool.submit(self.call, 'submit third')
        self.wait_count(2)
        self.assertTrue(self.call('status')['accepting'])
        self.assertFalse(self.server.expired(0))
        self.assertEqual(self.calls, [('run', 'first')])
        self.release.set()
        replies = [r.result(5) for r in (first, second, third)]
        self.assertEqual([r['text'] for r in replies], ['first','second','third'])
        self.assertEqual(len({r['request_id'] for r in replies}), 3)
        self.assertEqual(self.calls, [('run', x) for x in ('first','second','third')])

    def test_capacity_and_stop(self):
        first = self.hold()
        second = self.pool.submit(self.call, 'submit second')
        self.wait_count(1)
        with patch.object(s, 'MAX_WAITING', 1):
            self.assertEqual(self.call('submit full')['state'], 'queue_full')
        self.assertTrue(self.call('stop')['running'])
        self.assertFalse(second.result(3)['submitted'])
        self.release.set()
        self.assertEqual(first.result(3)['text'], 'first')
        self.assertEqual(self.calls, [('run','first')])

    def test_waiting_timeout(self):
        first = self.hold()
        with patch.object(s, 'QUEUE_SECONDS', 0.1):
            self.assertEqual(self.call('submit second')['state'], 'queue_timeout')
        self.release.set()
        first.result(3)
        self.assertEqual(self.calls, [('run', 'first')])

    def test_late_result_no_duplicate(self):
        with patch.object(s, 'POLL_SECONDS', 0.01):
            result = self.call('submit uncertain')
        self.assertEqual(result['state'], 'result')
        self.assertEqual(self.calls, [('run','uncertain'),('result','late')])

    def test_timeout_holds_latch(self):
        with patch.object(s, 'RESULT_SECONDS', 0.05):
            self.assertEqual(self.call('submit uncertain')['id'], 'late')
        self.assertFalse(self.call('submit other')['submitted'])
        self.assertEqual(self.calls, [('run', 'uncertain')])
        self.assertEqual(self.call('result late')['text'], 'late')

    def test_progress_clock(self):
        clock = s.ProgressClock(0)
        for t, n in [(100, 1), (250, 2), (400, 3)]:
            clock.observe((78, n), t)
        for sample in (None, (79, 100), (78, 3), (78, 1), (78, 3)):
            clock.observe(sample, 510)
        with patch.object(s.time, 'monotonic', return_value=579):
            self.assertEqual(clock.remaining(), 1)
        with patch.object(s.time, 'monotonic', return_value=580):
            self.assertEqual(clock.remaining(), 0)
        self.assertEqual(clock.updates, 3)

    def test_guarded_idle(self):
        def ui(digest, action, ticket, *args):
            return dict(prepare='ZK123456 aGVsbG8gZXhhY3Q=', submit='posted',
                        progress='78 3')[action]
        def invoke(action, *args):
            if action == 'status':
                return self.desktop(action)
            return dict(id=args[0], state='pending')
        self.session.invoke = s.Dispatch('digest', invoke, ui)
        self.session.guarded = True
        with patch.object(s, 'RESULT_SECONDS', 0.12), patch.object(s, 'POLL_SECONDS', 0.02):
            reply = self.call('submit hello')
        self.assertTrue(reply['idle_timeout'])
        self.assertEqual(reply['progress_updates'], 1)
        self.assertEqual(self.session.pending, 'ZK123456')

    @patch.object(s, 'close_skydive_window')
    def test_close_after_last_completion(self, close):
        self.assertIsNone(self.session.close_at)
        start = time.monotonic()
        self.call('submit one')
        self.assertGreaterEqual(self.session.close_at, start + 180)
        self.assertLessEqual(self.session.close_at, time.monotonic() + 180)
        self.session.close_at -= 179
        self.server.close_if_idle()
        close.assert_not_called()
        self.call('submit two')
        self.assertGreaterEqual(self.session.close_at, start + 180)
        self.session.close_at -= 181
        self.call('status')
        self.server.close_if_idle()
        self.server.close_if_idle()
        close.assert_called_once_with()

    @patch.object(s, 'close_skydive_window')
    def test_no_close_during_work_or_uncertainty(self, close):
        self.call('submit one')
        work = self.hold()
        self.session.close_at = 0
        self.server.close_if_idle()
        self.release.set()
        work.result()
        self.assertGreater(self.session.close_at, time.monotonic())
        self.session.pending = 'unknown'
        self.session.close_at = 0
        self.server.close_if_idle()
        close.assert_not_called()

    @patch.object(s, 'close_skydive_window')
    def test_no_close_with_draft_or_external_work(self, close):
        for state, draft in [('idle', True), ('working', False), ('active', False)]:
            self.session.close_at = 0
            self.session.invoke = lambda action: dict(state=state, draft=draft, ready=True, result_store=True)
            self.server.close_if_idle()
        close.assert_not_called()

    def test_no_idle_limit_until_stop(self):
        self.server.last_activity -= 7 * 86400
        self.assertFalse(self.server.expired(0))
        self.assertTrue(self.call('queue')['accepting'])
        self.assertEqual(self.call('stop')['state'], 'stopping')
        self.assertTrue(self.server.expired(0))
        self.assertFalse(self.server.idle_expired)

    def test_observers_do_not_prevent_idle_shutdown(self):
        self.server.last_activity -= 400
        for cmd in ('status','queue','list'):
            self.call(cmd)
        self.assertTrue(self.server.expired(180))
        self.assertTrue(self.server.idle_expired)


if __name__ == '__main__':
    unittest.main()
