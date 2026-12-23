from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Condition
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch, call

import skydive_server as s

TOKEN = 'a'*43+'='
OTHER = 'b'*43+'='
VOICE = 'voice '+TOKEN


class ActivityTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        clock = patch.object(s.time, 'monotonic', lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.server = SimpleNamespace(changed=Condition(), session=s.Session({}), active=None,
                                      waiting=[], running_job=False, last_activity=self.now)
        self.log = Mock()
        self.watch = s.ActivityMonitor(self.server, 'digest', 180, 5, self.log)
        self.watch.meter = Mock()
        self.watch.meter.sample.return_value = ('quiet', 0)
        self.state = VOICE
        self.actions = []
        def adapter(digest, action, token):
            if action == 'observe':
                return self.state
            if action == 'meter':
                return 'off'
            self.actions.append((action,token))
            return 'requested'
        stub = patch.object(s, 'adapter', side_effect=adapter)
        self.adapter = stub.start()
        self.addCleanup(stub.stop)

    def advance(self, seconds):
        for _ in range(seconds//5):
            self.now += 5
            self.watch.tick()

    def test_no_action_without_capture(self):
        for state in ('off', 'idle '+TOKEN, 'hidden', 'absent', 'unknown'):
            self.state = state
            self.advance(360)
        self.watch.meter.sample.assert_not_called()
        self.assertFalse(self.actions)

    def test_capture_return_starts_new_timer(self):
        self.watch.tick()
        self.advance(175)
        self.state = 'off'
        self.advance(360)
        self.state = VOICE
        self.advance(180)
        self.assertFalse(self.actions)
        self.advance(5)
        self.assertEqual(self.actions, [('halt', TOKEN)])

    def test_quiet_reasoning_only_stop_once(self):
        self.state = VOICE
        self.watch.tick()
        self.advance(400)
        self.assertEqual(self.actions, [('halt', TOKEN)])
        self.log.assert_any_call('halt_unconfirmed')

    def test_voice_peak_between_polls(self):
        self.state = VOICE
        self.watch.tick()
        self.advance(175)
        self.watch.meter.sample.return_value = ('quiet', self.now+2)
        self.advance(180)
        self.assertFalse(self.actions)
        self.advance(5)
        self.assertEqual(self.actions, [('halt', TOKEN)])
        self.state = 'off'
        self.advance(360)
        self.log.assert_any_call('halt_confirmed')
        self.assertEqual(self.actions, [('halt', TOKEN)])

    def test_unknown_and_sound(self):
        self.state = VOICE
        for status in ['sound', 'unknown']:
            self.watch.meter.sample.return_value = (status, 0)
            self.advance(200)
        self.assertFalse(self.actions)

    def test_new_job_or_activity_resets_timer(self):
        self.watch.tick()
        self.advance(175)
        self.state = VOICE.replace(TOKEN, OTHER)
        self.advance(175)
        self.server.last_activity = self.now
        self.advance(175)
        self.assertFalse(self.actions)
        self.advance(5)
        self.assertEqual(self.actions, [('halt', OTHER)])

    def test_draft_unknown_external_work_and_missing(self):
        for state in ('draft', 'busy', 'unknown', 'absent', 'hidden', 'error_COMException'):
            self.state = state
            self.advance(200)
        self.assertFalse(self.actions)

    def test_disable(self):
        self.watch.timeout = 0
        self.advance(200)
        self.adapter.assert_not_called()

    def test_concurrent_request(self):
        self.watch.tick()
        self.advance(175)
        def submit(*args):
            self.server.waiting.append('job')
            return VOICE
        self.adapter.side_effect = submit
        self.advance(5)
        self.assertEqual(self.adapter.call_args, call('digest','observe','-'))
        self.assertIsNone(self.server.active)

    def test_pending_or_running_and_gap(self):
        self.watch.tick()
        self.server.session.pending = 'ticket'
        self.advance(210)
        self.server.session.pending = None
        self.server.active = 'job'
        self.server.running_job = True
        self.advance(210)
        self.server.active = None
        self.server.running_job = False
        self.now += 300
        self.watch.tick()
        self.assertFalse(self.actions)

    def test_bounded_log(self):
        with TemporaryDirectory() as tmp:
            log = s.ActivityLog(Path(tmp).resolve())
            log.limit = 512
            for _ in range(100):
                log('busy')
            self.assertEqual(len(log.path.read_text().splitlines()), 1)
            log('idle')
            self.assertIn('previous_repeats=99', log.path.read_text())
            for i in range(50):
                log('event'+str(i))
            self.assertLessEqual(log.path.stat().st_size, 512)
            self.assertIn('event49', log.path.read_text())

    def test_read_only_status_does_not_renew(self):
        self.watch.tick()
        self.advance(170)
        self.server.active = 'status'
        self.advance(5)
        self.server.active = None
        self.advance(5)
        self.assertEqual(self.actions, [('halt', TOKEN)])

    def test_stop_requires_meter_off(self):
        self.watch.attempt = 'halt'
        self.adapter.side_effect = lambda *args: 'unknown'
        for _ in range(3):
            self.watch.verify('off')
        self.log.assert_any_call('halt_unconfirmed')
        self.assertNotIn(call('halt_confirmed'), self.log.call_args_list)

    def test_submit_during_final_check(self):
        self.watch.tick()
        self.advance(175)
        def enqueue(event):
            if event == 'halt_attempt':
                self.server.waiting.append('new')
        self.log.side_effect = enqueue
        self.advance(5)
        self.assertFalse(self.actions)
        self.assertIsNone(self.server.active)

    def test_missing_adapter(self):
        with TemporaryDirectory() as tmp:
            with s.monitor_activity(self.server, Path(tmp)/'session', None, (180, 5)):
                self.adapter.assert_not_called()
            self.assertIn('adapter_unavailable', (Path(tmp)/'skydive-activity.log').read_text())

    def test_helper_error_releases_server(self):
        self.watch.tick()
        self.advance(175)
        self.adapter.side_effect = [VOICE, OSError()]
        with self.assertRaises(OSError):
            self.advance(5)
        self.assertIsNone(self.server.active)
        self.assertFalse(self.server.session.stopping)
