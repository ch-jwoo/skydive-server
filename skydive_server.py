"""Windows session broker. Python 3.10+, standard library only."""
import argparse
import base64
import ctypes
from contextlib import contextmanager
import time
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import socket
import socketserver
import select
import threading
from collections import deque
import subprocess
import sys

MAX_WAITING = 16
QUEUE_SECONDS = 900
RESULT_SECONDS = 180
POLL_SECONDS = 3
ADDRESS = ('127.0.0.1', 47826)
SHA256 = '3dc872ace7e9eaa71798fb88b631ae658bb73e66e996f807b3610a531729f5c1'
CHECK = 'Return exactly SKY-SERVER-7391. Do not open or change anything.'


def current_sid():
    from ctypes import wintypes as w
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    api = ctypes.WinDLL('advapi32', use_last_error=True)
    token, size = w.HANDLE(), w.DWORD()
    if not api.OpenProcessToken(w.HANDLE(-1), 8, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        api.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
        buf = ctypes.create_string_buffer(size.value)
        if not api.GetTokenInformation(token, 1, buf, size, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        sid = w.LPWSTR()
        if not api.ConvertSidToStringSidW(ctypes.c_void_p.from_buffer(buf), ctypes.byref(sid)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return sid.value
        finally:
            kernel.LocalFree(sid)
    finally:
        kernel.CloseHandle(token)


def write_key(path, key):
    # A protected DACL at CREATE_NEW time avoids any inherited access window.
    import msvcrt
    from ctypes import wintypes as w
    class Attributes(ctypes.Structure):
        _fields_ = [('size', w.DWORD), ('descriptor', w.LPVOID), ('inherit', w.BOOL)]
    api = ctypes.WinDLL('advapi32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    sd = w.LPVOID()
    if not api.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            f'D:P(A;;FA;;;{current_sid()})', 1, ctypes.byref(sd), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        attrs = Attributes(ctypes.sizeof(Attributes), sd, False)
        kernel.CreateFileW.restype = w.HANDLE
        handle = kernel.CreateFileW(str(path), 0x40000000, 0, ctypes.byref(attrs), 1, 128, None)
        if handle == w.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        with os.fdopen(msvcrt.open_osfhandle(handle, os.O_BINARY | os.O_WRONLY), 'wb') as f:
            f.write(key)
    finally:
        kernel.LocalFree(sd)


@contextmanager
def verified(exe, digest):
    # Hold a read-only share through launch, denying replacement and writes.
    import msvcrt
    from ctypes import wintypes as w
    if exe.resolve(strict=True) != exe.absolute():
        raise ValueError('Unexpected executable link')
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileW.restype = w.HANDLE
    handle = kernel.CreateFileW(str(exe), 0x80000000, 1, None, 3, 128, None)
    if handle == w.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    with os.fdopen(msvcrt.open_osfhandle(handle, os.O_BINARY | os.O_RDONLY), 'rb') as f:
        if hashlib.sha256(f.read()).hexdigest() != digest:
            raise ValueError('Unexpected executable digest')
        yield


class ActivityLog:
    """Only fixed event names and counts. Never store text, audio or task identifiers."""
    limit = 1024 * 1024

    def __init__(self, folder):
        self.path = folder / 'skydive-activity.log'
        self.previous = None
        self.count = 0
        self.last = 0

    def __call__(self, event):
        import tempfile
        now = time.monotonic()
        if event == self.previous and now - self.last < 60:
            self.count += 1
            return
        stamp = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
        repeat = f' previous_repeats={self.count}' if self.count else ''
        entry = f'{stamp} {event}{repeat}\n'.encode('ascii')
        tmp = None
        try:
            old = b''
            if self.path.exists():
                if self.path.resolve() != self.path.absolute() or not self.path.is_file():
                    return
                with self.path.open('rb') as f:
                    f.seek(max(0, os.fstat(f.fileno()).st_size - self.limit))
                    old = f.read(self.limit)
            if len(old) + len(entry) > self.limit:
                old = old[-self.limit//2:].partition(b'\n')[2]
            with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as f:
                tmp = Path(f.name)
                f.write(old + entry)
            os.replace(tmp, self.path)
            self.previous, self.last, self.count = event, now, 0
        except OSError:
            pass
        finally:
            if tmp:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass


class VoiceMeter:
    """Only run while a voice session is observable. A missed sample invalidates silence."""
    def __init__(self, digest):
        self.digest = digest
        self.proc = None
        self.latest = (0, 0, 'unknown')

    def read(self, proc):
        reset = 0
        last = 0
        for line in proc.stdout:
            now = time.monotonic()
            state = {b'quiet': 'quiet', b'sound': 'sound'}.get(line.strip(), 'unknown')
            if now - last > 2.5 or state != 'quiet':
                reset = now
            last = now
            self.latest = now, reset, state

    def sample(self):
        if self.proc is None or self.proc.poll() is not None:
            self.close()
            exe = adapter_path(self.digest)
            with verified(exe, self.digest):
                self.proc = subprocess.Popen([str(exe), 'listen', '-'], cwd=exe.parent,
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW)
            self.reader = threading.Thread(target=self.read, args=(self.proc,), daemon=True)
            self.reader.start()
        last, reset, state = self.latest
        if time.monotonic() - last > 2.5:
            return 'unknown', time.monotonic()
        return state, reset

    def close(self):
        if self.proc is not None:
            self.proc.stdin.close()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()  # our meter helper only
                self.proc.wait()
            self.reader.join()
            self.proc.stdout.close()
            self.proc = None
            self.latest = (0, 0, 'unknown')


class ActivityMonitor:
    def __init__(self, server, digest, timeout, interval, log):
        self.server, self.digest = server, digest
        self.timeout, self.interval, self.log = timeout, interval, log
        self.meter = VoiceMeter(digest)
        self.token = None
        self.last = self.checked = time.monotonic()
        self.attempt = None
        self.attempted_token = None
        self.checks = 0
        self.stop = threading.Event()

    def blocked(self):
        s = self.server
        return (s.active or s.waiting or s.session.pending is not None or
                s.session.stopping or self.stop.is_set())

    def hold(self, reason):
        self.last = time.monotonic()
        self.log(reason)

    def tick(self):
        if not self.timeout:
            return
        s = self.server
        with s.changed:
            blocked = bool(self.blocked())
            protected = bool(s.running_job or s.waiting or s.session.pending is not None)
            generation = s.last_activity
        if blocked:
            if protected:
                self.hold('protected_request')
                self.meter.close()
            return
        raw = adapter(self.digest, 'observe', '-')
        now = time.monotonic()
        if now - self.checked > self.interval + 5:
            self.hold('observation_gap')
        self.checked = now
        if self.attempt:
            self.verify(raw)
        match = re.fullmatch(r'voice ([A-Za-z0-9+/]{43}=)', raw)
        if not match:
            self.meter.close()
            self.token = None
            if raw in ('off', 'absent'):
                self.attempted_token = None
                self.hold('microphone_off' if raw == 'off' else 'app_absent')
            else:
                self.hold('protected_' + (raw if raw in ('busy', 'draft') else 'unknown'))
            return

        token = match.group(1)
        if self.token != token:
            if self.token is None:
                self.log('microphone_on')
            self.token = token
            self.hold('activity_changed')
        state, reset = self.meter.sample()
        if reset > self.last:
            self.last = reset
            self.log('sound_or_meter_gap')
        if state != 'quiet':
            self.hold('meter_' + state)
            return
        if (self.attempt or self.attempted_token == token
                or now - max(self.last, generation) < self.timeout):
            return
        with s.changed:
            if self.blocked() or generation != s.last_activity:
                return
            s.active = 'activity-check'
        try:
            self.attempt, self.checks = 'halt', 0
            self.attempted_token = token
            self.log('halt_attempt')
            with s.changed:
                if s.session.stopping or self.stop.is_set() or s.waiting:
                    self.attempt = self.attempted_token = None
                    return
            result = adapter(self.digest, 'halt', token)
            self.log('halt_requested' if result == 'requested' else 'halt_unconfirmed')
        finally:
            with s.changed:
                s.active = None
                s.changed.notify_all()

    def verify(self, state):
        self.checks += 1
        confirmed = state == 'off' and adapter(self.digest, 'meter', '-') == 'off'
        if confirmed:
            self.log(self.attempt + '_confirmed')
        elif self.checks >= 3:
            self.log(self.attempt + '_unconfirmed')
        else:
            return
        self.attempt = None
        self.last = time.monotonic()

    def run(self):
        try:
            while not self.stop.wait(self.interval):
                try:
                    self.tick()
                except Exception:
                    self.hold('observation_error')
        finally:
            self.meter.close()


@contextmanager
def monitor_activity(server, path, digest, settings):
    timeout, interval = settings
    log = ActivityLog(path.parent)
    if not timeout or not digest:
        log('disabled' if not timeout else 'adapter_unavailable')
        yield
        return
    monitor = ActivityMonitor(server, digest, timeout, interval, log)
    thread = threading.Thread(target=monitor.run, daemon=True)
    log('monitor_started')
    thread.start()
    try:
        yield
    finally:
        monitor.stop.set()
        thread.join()
        log('monitor_stopped')


def cli(*args):
    exe = Path.home()/'.local/bin/skydive.exe'
    with verified(exe, SHA256):
        proc = subprocess.run([str(exe), *args], cwd=exe.parent, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=120, creationflags=subprocess.CREATE_NO_WINDOW)
    data = json.loads(proc.stdout)
    if not isinstance(data, dict) or proc.returncode and data.get('state') == 'result':
        raise ValueError('Invalid CLI output')
    return data


DIAGNOSTICS = ('diagnose', 'diagnose-write')


def adapter(digest, action, ticket, text='', *, previous=()):
    if action == 'halt':
        valid = re.fullmatch(r'[A-Za-z0-9+/]{43}=', ticket)
    else:
        valid = action in ('diagnose', 'prepare', 'capability', 'inspect', 'activate', 'expand', 'observe', 'meter') or re.fullmatch('ZK[0-9]{6}', ticket)
    if not re.fullmatch('[a-f0-9]{64}', digest) or not valid:
        raise ValueError('Invalid adapter or ticket')
    exe = adapter_path(digest)
    with verified(exe, digest):
        proc = subprocess.run([str(exe), action, ticket, *previous], cwd=exe.parent, input=text.encode(),
                              capture_output=True, timeout=35, creationflags=subprocess.CREATE_NO_WINDOW)
    return proc.stdout.decode('ascii').strip()


# Fixed diagnostics only. No editor values, lengths or hashes cross the adapter boundary.
EDITOR_REFUSALS = {
    'user_active': '사용자 입력이 감지되어 전송 전에 중단했습니다.',
    'editor_busy': '전송 전에 작업이 시작되어 중단했습니다.',
    'editor_collapsed': '전송 전에 패널이 접혔습니다. 초안 변경 여부는 확인되지 않았습니다.',
    'editor_unavailable': '전송 전에 입력창을 확인할 수 없었습니다.',
    'editor_replaced': '전송 전에 창 또는 입력 요소가 교체되었습니다.',
    'draft_text_changed': '같은 입력창의 텍스트가 변경되어 전송하지 않았습니다.',
    'draft_changed': '이전 어댑터에서 입력창 또는 텍스트 변경을 감지했습니다.',
}


def valid_diagnostic(data):
    # Strict boundary: a malformed provider response must not leak UI strings.
    flags = {'foreground_changed', 'focus_changed', 'focus_unknown', 'input_changed'}
    if set(data) != flags | {'before', 'reason'} or any(type(data[k]) is not bool for k in flags):
        return False
    if data['reason'] not in ('observed', 'incomplete_tree', 'input_resumed', 'focus_unstable'):
        return False
    counts = {'hidden_edits', 'hidden_buttons', 'other_buttons', 'id_only', 'name_only'}
    bits = {'editor', 'value_pattern', 'editor_enabled', 'other_edit', 'send',
            'writable', 'draft', 'expand', 'invoke', 'enabled', 'same_root', 'multiple',
            'direct', 'background', 'focused'}
    frame = data['before']
    if frame is not None:
        if not isinstance(frame, dict) or set(frame) != counts | bits | {'diagnosis'}:
            return False
        if any(type(frame[k]) is not int or frame[k] < 0 for k in counts):
            return False
        if any(type(frame[k]) is not bool for k in bits):
            return False
        if frame['diagnosis'] not in (None, 'closed', 'working', 'active', 'setup_required',
                'access_denied', 'incomplete_tree', 'ambiguous_controls', 'readonly', 'editable',
                'unrecognized_editor', 'panel_collapsed', 'taskbar_only', 'window_missing', 'composer_missing'):
            return False
    return True


class Dispatch:
    def __init__(self, digest, invoke=cli, ui=adapter):
        self.digest, self.invoke, self.ui = digest, invoke, ui
        self.previous = ()

    def __call__(self, action, *args):
        if action not in ('run', 'probe'):
            return self.invoke(action, *args)
        try:
            ticket, encoded = self.ui(self.digest, 'prepare', '-', args[0]).split(' ', 1)
            text = base64.b64decode(encoded, validate=True).decode('utf-8')
            if not re.fullmatch('ZK[0-9]{6}', ticket) or not text.startswith(args[0] + ' '):
                raise ValueError('Unexpected preparation')
        except (OSError, ValueError, subprocess.SubprocessError):
            return dict(state='not_sent', reason='prepare_failed')
        try:
            options = {'previous': self.previous} if self.previous else {}
            stage = self.ui(self.digest, 'probe' if action == 'probe' else 'submit', ticket, text, **options)
            if stage != 'posted':
                if stage in EDITOR_REFUSALS or stage in (
                        'not_ready', 'not_empty', 'no_focus', 'not_sent_cleared',
                        'not_sent_preserved', 'unavailable', 'mismatch',
                        'not_sent_restored', 'not_sent_restore_pending'):
                    return dict(state='not_sent', id=ticket, reason=stage)
                return dict(state='unconfirmed', id=ticket, reason=stage)
            result = self.invoke('result', ticket)
            if result.get('id') != ticket:
                return dict(state='unconfirmed', id=ticket)
            return result
        except (OSError, ValueError, subprocess.SubprocessError):
            return dict(state='unconfirmed', id=ticket, reason='dispatch_error')

    def panel(self, action):
        try:
            code = self.ui(self.digest, action, '-')
        except (OSError, ValueError, subprocess.SubprocessError):
            return 'inspection_failed'
        match = re.fullmatch(r'(activated|expanded) ([0-9]{1,19}) ([0-9]{1,10}) ([0-9]{1,10})', code)
        if match:
            code = match[1]
            if not self.previous:
                self.previous = match.groups()[1:]
        if action == 'capability' and code in ('invoke', 'idle_focus', 'unavailable'):
            return code
        if code in ('active', 'working'):
            return 'busy'
        if (action, code) in (('activate', 'activated'), ('expand', 'expanded')):
            return code
        return code if code in HINTS else 'inspection_failed'

    # UIA ValuePattern offers no atomic compare-and-set. Neither RPC flags
    # nor adapter output can opt a production broker into a write.
    atomic_probe = None

    def diagnose(self):
        try:
            raw = self.ui(self.digest, 'diagnose', '-')
            if raw in ('closed', 'desktop_locked', 'access_denied', 'inspection_failed'):
                return dict(state='refused', reason=raw)
            data = json.loads(raw)
            if not isinstance(data, dict) or not valid_diagnostic(data):
                raise ValueError
        except (OSError, ValueError, subprocess.SubprocessError):
            return dict(state='unconfirmed', reason='diagnostic_error')
        if data['input_changed']:
            data['reason'] = 'input_resumed'
        elif data['foreground_changed'] or data['focus_changed'] or data['focus_unknown']:
            data['reason'] = 'focus_unstable'
        ok = data['reason'] == 'observed' and data['before'] is not None
        return dict(state='diagnostic' if ok else 'refused', **data)

    def progress(self, ticket):
        try:
            value = self.ui(self.digest, 'progress', ticket)
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
        if re.fullmatch(r'[1-9][0-9]{0,18} [0-9]{1,19}', value):
            return tuple(map(int, value.split()))
        return None

    def finish(self, ticket, action='finish'):
        try:
            return self.ui(self.digest, action, ticket)
        except (OSError, ValueError, subprocess.SubprocessError):
            return 'cleanup_pending' if action == 'complete' else 'restore_pending'


def ready(status, guarded=False):
    if (status.get('result_store') is not True or status.get('ui_access') is False
            or status.get('composer') is False or status.get('state') not in (None, 'idle')):
        return False
    if status.get('draft') is False:
        return status.get('ready') is True
    return (guarded and status.get('composer') is True and status.get('draft') is True
            and status.get('state') == 'idle'
            and status.get('ui_access') is True)


HINTS = {
    'user_active': '입력 중이라 패널을 열지 않았습니다. 입력이 멈춘 후 확인하세요.',
    'taskbar_only': '작업 표시줄용 창만 보입니다. 시작 메뉴에서 Skydive를 다시 여세요.',
    'panel_collapsed': '펼치기 버튼만 보입니다. Control computer를 펼치세요.',
    'composer_missing': '입력창과 펼치기 버튼을 찾지 못했습니다. Control computer를 열고 앱 버전을 확인하세요.',
    'unrecognized_editor': '다른 입력란만 보입니다. UI 변경 가능성이 있습니다. Control computer 입력창과 앱 버전을 확인하세요.',
    'ambiguous_controls': '대상 컨트롤이 여러 개입니다. Skydive 작업 창을 하나만 남기세요.',
    'incomplete_tree': 'UI 탐색이 불완전합니다. 창이 안정된 뒤 status로 확인하세요.',
    'window_missing': '보이는 작업 창이 없습니다. Skydive 창을 복원하세요.',
    'readonly': '입력창이 비활성 상태입니다. 편집 가능해진 뒤 확인하세요.',
    'editable': '입력창은 보이지만 CLI 준비 상태와 다릅니다. 잠시 뒤 status를 확인하세요.',
    'desktop_locked': 'Windows 데스크톱 잠금을 해제하세요.',
    'closed': 'Skydive 앱을 여세요.',
    'setup_required': 'Skydive 초기 설정을 완료하세요.',
    'access_denied': 'Skydive UI 접근 권한과 Windows 세션을 확인하세요.',
    'store_unavailable': '결과 저장소를 확인할 수 없습니다. Skydive 계정과 저장소 접근 권한을 확인하세요.',
    'draft_present': '기존 입력을 보호했습니다. 초안을 직접 확인하세요.',
    'blocked': '미확정 작업이 있습니다. result ID와 대상 화면을 확인하고 재제출하지 마세요.',
    'busy': '기존 작업이 끝날 때까지 기다리세요.',
    'inspection_failed': 'UI 어댑터 상태를 확인할 수 없습니다. 설치 및 권한을 확인하세요.',
    'adapter_missing': '자동 복구 어댑터가 없습니다. 검토된 어댑터 설치와 기존 작업을 확인하세요.',
    'cannot_expand': '버튼을 자동으로 펼칠 수 없습니다. Control computer를 직접 여세요.',
    'activation_failed': '창을 자동으로 열 수 없습니다. 시작 메뉴에서 Skydive를 여세요.',
}
RECOVERY_ACTION = {'taskbar_only': 'activate', 'panel_collapsed': 'expand'}
TRANSIENT = set(RECOVERY_ACTION) | {
    'composer_missing', 'incomplete_tree', 'editable', 'window_missing', 'readonly', 'unrecognized_editor',
}


def diagnosis(status, guarded):
    state = status.get('state')
    if state in ('working', 'active', 'busy'):
        return 'busy'
    if state in ('closed', 'setup_required', 'access_denied'):
        return state
    if status.get('ui_access') is False:
        return 'access_denied'
    if status.get('result_store') is not True:
        return 'store_unavailable'
    if ready(status, guarded):
        return 'ready'
    if status.get('draft') is True:
        if (guarded and state == 'idle' and status.get('ui_access') is True
                and status.get('composer') is False):
            return 'inspect'
        return 'draft_present'
    if status.get('draft') is not False:
        return 'inspection_failed'
    if status.get('ui_access') is not True or state not in ('unknown', 'idle'):
        return 'inspection_failed'
    if not guarded:
        return 'adapter_missing'
    return 'inspect'


def diagnostic_marker(path):
    return path.with_suffix('.diagnostic-pending')


def check_diagnostic_marker(path):
    # Inaccessible and partial records fail closed too. Never clear this
    # record on process exit, startup, ticket polling, timeout or disconnect.
    try:
        diagnostic_marker(path).lstat()
    except FileNotFoundError:
        return
    except OSError:
        pass
    raise StartupFailure('diagnostic_pending', 'Manual review required before restarting.')


class Session:
    def __init__(self, tasks, invoke=cli, *, session_path=None):
        self.session_path = session_path
        self.diagnostic_pending = False
        if session_path is not None:
            check_diagnostic_marker(session_path)
        self.tasks = dict(tasks)
        self.invoke = invoke
        self.guarded = isinstance(invoke, Dispatch)
        if self.guarded and self.tasks.get('check') == CHECK:
            self.tasks.setdefault('check-draft', CHECK)
        self.pending = None
        self.replace_ticket = None
        self.ids = set()
        self.stopping = False

    def preflight(self, mode='status', check=None, attempted=None):
        deadline = time.monotonic() + 5
        if attempted is None:
            attempted = set()
        while True:
            status = self.invoke('status')
            # Opening the panel can reveal an existing draft. Use the same readiness
            # checks as an already open editor. EnterOnce verifies stability before writing.
            reason = 'blocked' if self.pending is not None else diagnosis(status, self.guarded)
            if reason == 'inspect':
                reason = self.invoke.panel('inspect')
                if (reason in RECOVERY_ACTION and mode in ('prepare', 'submit')
                        and status.get('composer') is False and reason not in attempted):
                    if check and (refusal := check()):
                        return refusal
                    attempted.add(reason)
                    outcome = self.invoke.panel(RECOVERY_ACTION[reason])
                    if outcome in ('activated', 'expanded'):
                        # Idle waiting precedes the UI transition and has a separate limit.
                        deadline = time.monotonic() + 5
                    else:
                        reason = outcome
            result = dict(status, reason=reason, hint=HINTS.get(reason),
                          blocked=self.pending is not None, can_submit=reason == 'ready',
                          guarded=self.guarded, dynamic=True)
            if attempted:
                result['recovery_attempted'] = sorted(attempted)
            retry = reason in TRANSIENT or (mode == 'wait' and reason == 'busy')
            if mode == 'status' or not retry or time.monotonic() >= deadline:
                return result
            time.sleep(0.4)
            if check and (refusal := check()):
                return refusal

    def diagnostic_write(self, check):
        # Reserved for an atomic provider. No current Windows adapter has
        # this capability. Even an apparent success requires human review.
        probe = self.invoke.atomic_probe
        if probe is None or self.session_path is None:
            return dict(state='refused', reason='write_disabled')
        status = self.invoke('status')
        if (not ready(status) or status.get('state') != 'idle' or
                status.get('composer') is not True or status.get('ui_access') is not True):
            return dict(state='refused', reason=diagnosis(status, False))
        if check and (refusal := check()):
            return refusal
        self.diagnostic_pending = True
        self.pending = ''
        try:
            with diagnostic_marker(self.session_path).open('xb') as record:
                record.write(b'review-required-v1\n')
                record.flush()
                os.fsync(record.fileno())
            if not self.stopping and not (check and check()):
                probe()
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        return dict(state='blocked', reason='diagnostic_pending', cleanup_unconfirmed=True)

    def handle(self, command, *, wait_ready=None, before_send=None, check=None):
        if self.diagnostic_pending and command not in ('stop', 'list'):
            return dict(state='blocked', reason='diagnostic_pending', blocked=True,
                        can_submit=False, submitted=False, cleanup_unconfirmed=True)
        if command in DIAGNOSTICS:
            if not self.guarded:
                return dict(state='unsupported', reason='adapter_missing')
            if self.pending is not None:
                return dict(state='blocked')
            if self.invoke.digest == LEGACY_ADAPTER:
                return dict(state='unsupported', reason='legacy_adapter')
            if command == 'diagnose-write':
                return self.diagnostic_write(check)
            if check and (refusal := check()):
                return refusal
            return self.invoke.diagnose()
        if command == 'stop':
            self.stopping = True
            return dict(state='stopping')
        if command == 'list':
            return dict(state='jobs', names=sorted(self.tasks), dynamic=True)
        if command in ('status', 'prepare', 'wait'):
            admin = bool(ctypes.windll.shell32.IsUserAnAdmin()) if os.name == 'nt' else False
            result = dict(self.preflight(command, check), elevated=admin, server_version='1.4.0')
            if self.guarded and ADAPTER_SHA256 and self.invoke.digest == ADAPTER_SHA256:
                result['adapter_version'] = adapter_version(self.invoke.digest)
                if result.get('can_submit') and self.invoke.ui is adapter and os.name == 'nt':
                    result['submission_mode'] = self.invoke.panel('capability')
            return result
        if command.startswith('restore '):
            ticket = command[8:]
            if not self.guarded or not re.fullmatch('ZK[0-9]{6}', ticket):
                return dict(state='denied')
            if self.pending is not None:
                return dict(state='blocked', id=self.pending)
            return dict(state=self.invoke.finish(ticket, 'restore'), id=ticket)
        if command.startswith('result '):
            ticket = command[7:]
            if ticket not in self.ids:
                return dict(state='unknown_ticket')
            result = self.invoke('result', ticket)
            if result.get('id') != ticket:
                return dict(state='unconfirmed')
        elif command.startswith(('run ', 'submit ')):
            if command.startswith('submit '):
                task = command[7:]
                if not valid_task(task):
                    return dict(state='invalid_task')
            else:
                task = self.tasks.get(command[4:])
                if task is None:
                    return dict(state='denied')
            if self.pending is not None:
                return dict(state='blocked', id=self.pending)
            if self.guarded:
                self.invoke.previous = ()
            attempted = set()
            while True:
                status = self.preflight('submit', check, attempted)
                if status.get('submitted') is False:
                    return status
                if status['can_submit']:
                    break
                if wait_ready is None or status.get('state') not in ('active', 'working'):
                    return dict(state='not_ready', submitted=False, status=status,
                                reason=status['reason'], hint=status['hint'])
                refusal = wait_ready()
                if refusal:
                    return refusal
            if before_send:
                refusal = before_send()
                if refusal:
                    return refusal
            # Latch before dispatch. Never submit another task on ambiguous delivery.
            self.pending = ''
            probe = self.guarded and command == 'run check-draft' and task == CHECK
            result = self.invoke('probe' if probe else 'run', task)
            if result.get('state') == 'not_sent':
                self.pending = None
                result['submitted'] = False
                result['hint'] = {
                    'not_ready': '전송 직전 화면이 바뀌었습니다. status로 다시 확인하세요.',
                    'not_empty': '입력창 상태가 바뀌었습니다. 기존 입력을 확인하세요.',
                    'no_focus': '입력창 포커스를 확인하지 못했습니다. Skydive 창을 확인하세요.',
                    **EDITOR_REFUSALS,
                    'not_sent_restore_pending': '초안 복원이 보류됐습니다. 티켓과 현재 입력을 확인한 뒤 restore ID를 사용하세요.',
                }.get(result.get('reason'), '전송하지 않았습니다. 티켓과 Skydive 입력창을 확인하세요.')
                return result
            ticket = result.get('id')
            if not isinstance(ticket, str) or not re.fullmatch('[A-Za-z0-9_-]{1,64}', ticket):
                return dict(state='unconfirmed')
            self.pending = ticket
            self.replace_ticket = ticket if command.startswith('submit ') else None
            self.ids.add(ticket)
        else:
            return dict(state='denied')
        if result.get('state') in ('result', 'failed') and result.get('request_matched') is True:
            if self.pending == ticket:
                if isinstance(self.invoke, Dispatch):
                    # Remember the original command across later result ID polls.
                    replace = self.replace_ticket == ticket and result['state'] == 'result'
                    result['draft_cleanup'] = self.invoke.finish(ticket, 'complete' if replace else 'finish')
                self.replace_ticket = None
                self.pending = None
            return result
        return dict(state='unconfirmed', id=ticket, reason=result.get('reason', result.get('state')))


def sign(key, payload):
    return hmac.digest(key, payload, 'sha256').hex().encode()


def line(stream, limit):
    data = stream.readline(limit + 1)
    if len(data) > limit or not data.endswith(b'\n'):
        raise ValueError('Invalid message')
    return data[:-1]


class Handler(socketserver.StreamRequestHandler):
    timeout = 4

    def handle(self):
        try:
            nonce = secrets.token_hex(32).encode()
            self.wfile.write(nonce + b' ' + sign(self.server.key, b'S'+nonce) + b'\n')
            tag, command = line(self.rfile, 4096).split(b' ', 1)
            if not hmac.compare_digest(tag, sign(self.server.key, b'Q'+nonce+command)):
                return
            try:
                result = self.server.dispatch(command.decode('utf-8'), self.connection)
            except (OSError, ValueError, subprocess.SubprocessError):
                result = dict(state='cli_error', blocked=self.server.session.pending is not None)
            payload = json.dumps(result).encode()
            tag = sign(self.server.key, b'R'+nonce+command+b'\0'+payload)
            self.wfile.write(tag+b' '+payload+b'\n')
        except (ValueError, OSError):
            return


class ProgressClock:
    """Only strictly increasing evidence for one matched task renews the wait."""
    def __init__(self, started):
        self.last = started
        self.task = None
        self.high = 0
        self.updates = 0

    def observe(self, sample, now):
        if sample is None:
            return
        task, amount = sample
        if self.task is None:
            self.task = task
        if task == self.task and amount > self.high:
            self.high = amount
            self.last = now
            self.updates += 1

    def remaining(self):
        return max(0, self.last + RESULT_SECONDS - time.monotonic())


class Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    """Authenticate independently. A single FIFO turn owns the desktop and tickets."""
    request_queue_size = 32
    daemon_threads = False

    def __init__(self, session, key, address=ADDRESS):
        self.idle_expired = False
        self.last_activity = time.monotonic()
        self.session, self.key = session, key
        self.changed = threading.Condition()
        self.waiting = deque()
        self.active = None
        self.running_job = False
        self.diagnostic_write = False
        self.admission = threading.BoundedSemaphore(MAX_WAITING + 8)
        super().__init__(address, Handler)

    def process_request(self, sock, address):
        if not self.admission.acquire(blocking=False):
            self.shutdown_request(sock)
            return
        try:
            super().process_request(sock, address)
        except BaseException:
            self.admission.release()
            raise

    def process_request_thread(self, sock, address):
        try:
            super().process_request_thread(sock, address)
        finally:
            self.admission.release()

    def expired(self, idle):
        with self.changed:
            if (idle and not self.session.stopping and not self.active and not self.waiting
                    and time.monotonic() - self.last_activity >= idle):
                self.idle_expired = True
                self.session.stopping = True
            return self.session.stopping and not self.active

    def queue_info(self):
        return dict(running=self.running_job, queued=len(self.waiting), capacity=MAX_WAITING,
                    accepting=not self.session.stopping and not self.diagnostic_write and len(self.waiting)<MAX_WAITING
                    and (self.running_job or self.session.pending is None))

    def dispatch(self, command, sock):
        is_job = command.startswith(('run ', 'submit '))
        with self.changed:
            if command == 'stop':
                self.session.stopping = True
                self.changed.notify_all()
                return dict(state='stopping', running=self.running_job)
            if command == 'queue':
                return dict(state='queue', **self.queue_info())
            if command == 'list':
                return self.session.handle(command)
            if command == 'wait':
                self.changed.wait_for(lambda: self.session.stopping or not (self.active or self.waiting),
                                      timeout=5)
            if self.session.stopping:
                return dict(state='stopping', submitted=False)
            if command in ('status', 'prepare', 'wait') and (self.active or self.waiting):
                return dict(state='busy', reason='busy', hint=HINTS['busy'], can_submit=False, dynamic=True,
                            guarded=self.session.guarded, **self.queue_info())
            if not is_job and (self.active or self.waiting):
                return dict(state='busy', **self.queue_info())
            if is_job and self.diagnostic_write:
                return dict(state='busy', submitted=False, **self.queue_info())
            if is_job and len(self.waiting) >= MAX_WAITING:
                return dict(state='queue_full', submitted=False)
            token = secrets.token_hex(12)
            arrived = time.monotonic()
            self.waiting.append(token)
            try:
                while self.active or self.waiting[0] != token:
                    refusal = self.refuse(sock, arrived)
                    if refusal:
                        return refusal
                    self.changed.wait(0.5)
                refusal = self.refuse(sock, arrived)
                if refusal:
                    return refusal
                self.active = token
                self.running_job = is_job
                self.diagnostic_write = command == 'diagnose-write'
            finally:
                self.waiting.remove(token)
                self.changed.notify_all()
        try:
            if not is_job:
                result = self.session.handle(command, check=lambda: self.refuse(sock, arrived))
                if command == 'status':
                    with self.changed:
                        result.update(self.queue_info(), running=False,
                                      accepting=self.session.pending is None and
                                      not self.session.stopping and len(self.waiting)<MAX_WAITING)
                return result
            if self.session.pending is not None:
                return dict(state='blocked', submitted=False, request_id=token, hint=HINTS['blocked'])
            def wait_ready():
                with self.changed:
                    if time.monotonic() - started >= RESULT_SECONDS:
                        return dict(state='desktop_busy', submitted=False)
                    self.changed.wait(min(POLL_SECONDS, 1))
                    return self.refuse(sock, arrived)
            started = time.monotonic()
            def before_send():
                nonlocal started
                started = time.monotonic()
                return self.refuse(sock, arrived)
            result = self.session.handle(command, wait_ready=wait_ready, before_send=before_send,
                                         check=lambda: self.refuse(sock, arrived))
            # The CLI wait may finish before Skydive. Poll only this exact ticket.
            clock = ProgressClock(started)
            while (result.get('state') == 'unconfirmed' and result.get('id')
                   and result.get('reason') in ('pending', 'timeout', 'unconfirmed', 'unverified')
                   and not self.session.stopping):
                if self.session.guarded:
                    sample = self.session.invoke.progress(result['id'])
                    clock.observe(sample, time.monotonic())
                remaining = clock.remaining()
                if not remaining:
                    result['idle_timeout'] = True
                    break
                with self.changed:
                    self.changed.wait_for(lambda: self.session.stopping,
                                          timeout=min(POLL_SECONDS, remaining))
                if self.session.stopping:
                    break
                if not self.session.guarded and not clock.remaining():
                    # Unguarded CLI has no task progress probe.
                    continue
                result = self.session.handle('result '+result['id'])
            return dict(result, request_id=token, queue_wait_ms=int((started-arrived)*1000),
                        progress_updates=clock.updates)
        finally:
            with self.changed:
                if is_job or command.startswith('restore '):
                    self.last_activity = time.monotonic()
                self.active = None
                self.diagnostic_write = False
                self.running_job = False
                self.changed.notify_all()

    def refuse(self, sock, arrived):
        if self.session.stopping:
            return dict(state='stopping', submitted=False)
        if time.monotonic()-arrived >= QUEUE_SECONDS:
            return dict(state='queue_timeout', submitted=False)
        # This protocol accepts one request per connection. EOF cancels an
        # unstarted job, never one already sent to the desktop.
        if select.select([sock], [], [], 0)[0]:
            return dict(state='disconnected', submitted=False)
        return None


def request(key, command, address=ADDRESS):
    command = command.encode('utf-8')
    with socket.create_connection(address, timeout=4) as sock, sock.makefile('rb') as stream:
        sock.settimeout(8)
        nonce, proof = line(stream, 131).split(b' ', 1)
        if not hmac.compare_digest(proof, sign(key, b'S'+nonce)):
            raise ValueError('Server not authenticated')
        if not re.fullmatch(b'[0-9a-f]{64}', nonce):
            raise ValueError('Invalid challenge')
        sock.sendall(sign(key, b'Q'+nonce+command)+b' '+command+b'\n')
        # A progressing job can outlive any fixed client timeout. The server
        # enforces admission and inactivity timeouts independently.
        sock.settimeout(None if command.startswith((b'run ', b'submit ')) else 300)
        tag, payload = line(stream, 1048576).split(b' ', 1)
        if not hmac.compare_digest(tag, sign(key, b'R'+nonce+command+b'\0'+payload)):
            raise ValueError('Invalid response')
        return json.loads(payload)


def valid_task(task):
    return (bool(task) and not task.startswith('-') and task == task.strip()
            and task.isprintable() and len(task.encode('utf-16-le')) <= 1600)


MAX_RUN_LOGS = 32


def prune_run_logs(current):
    # Only remove files matching our exact random run name, never the active log.
    previous = []
    for item in current.parent.glob('skydive-server-*.log'):
        if item != current and re.fullmatch(r'skydive-server-[0-9a-f]{16}\.log', item.name):
            try:
                previous.append((item.lstat().st_mtime_ns, item))
            except OSError:
                continue
    for _, item in sorted(previous, reverse=True)[MAX_RUN_LOGS - 1:]:
        try:
            item.unlink()
        except OSError:
            continue


# Wait on the original process object, even if its PID is later reused.
# stdout inherits the exclusive run log's file position. Never reopen its path.
EXIT_WATCHER = """
import _winapi, sys, time
handle = int(sys.argv[1])
_winapi.WaitForSingleObject(handle, _winapi.INFINITE)
code = _winapi.GetExitCodeProcess(handle) & 0xffffffff
print(time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
      f'process_exit code={code} hex=0x{code:08X}', flush=True)
"""


BACKGROUND_LOADER = (
    "import hashlib,os,pathlib,sys;"
    "p=pathlib.Path(sys.argv[1]);"
    "b=p.read_bytes();"
    "hashlib.sha256(b).hexdigest()==sys.argv[2] or sys.exit(3);"
    "os.path.samefile(os.environ['LOCALAPPDATA'],sys.argv[3]) or sys.exit(4);"
    "ns={'__name__':'skydive_background','__file__':str(p)};"
    "exec(compile(b,str(p),'exec'),ns);ns['launch_background']()"
)

def job_state():
    member = ctypes.c_int()
    if ctypes.windll.kernel32.IsProcessInJob(ctypes.c_void_p(-1), None, ctypes.byref(member)):
        return 'yes' if member.value else 'no'
    return 'unknown'


def launch_background():
    # Called only by the verified -I -S loader. Reuse the original digest and
    # profile checks in the child. A marker prevents recursion with nested jobs.
    global launch_mode
    if sys.argv[4] == 'detached':
        launch_mode = 'detached'
    elif job_state() != 'no':
        command = [sys.executable, '-I', '-S', '-c', BACKGROUND_LOADER,
                   *sys.argv[1:4], 'detached', *sys.argv[5:]]
        try:
            subprocess.Popen(command, creationflags=subprocess.CREATE_BREAKAWAY_FROM_JOB |
                             subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            launch_mode = f'fallback_{exc.winerror or 0}'
        else:
            return
    sys.argv = [sys.argv[1], 'background', *sys.argv[5:]]
    main()


launch_mode = 'direct'


def watch_exit(log):
    import _winapi
    process = _winapi.GetCurrentProcess()
    # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
    handle = _winapi.DuplicateHandle(process, process, process, 0x101000, True, 0)
    try:
        startup = subprocess.STARTUPINFO(lpAttributeList={'handle_list': [handle]})
        return subprocess.Popen(
            [sys._base_executable, '-I', '-S', '-c', EXIT_WATCHER, str(handle)],
            stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.DEVNULL,
            startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW)
    finally:
        _winapi.CloseHandle(handle)


@contextmanager
def lifecycle_log(path, idle, *, watch=False):
    # Create a new file for each elevated run. Never append through an existing link.
    log = None
    def record(event):
        if log is not None:
            try:
                print(time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), event[:200], file=log, flush=True)
            except OSError:
                pass
    try:
        try:
            current = path.with_name(f'skydive-server-{secrets.token_hex(8)}.log')
            log = current.open('x', encoding='ascii', errors='replace')
            prune_run_logs(current)
        except OSError:
            pass
        record(f'start pid={os.getpid()} idle_seconds={idle}')
        if watch and log is not None and os.name == 'nt':
            try:
                record(f'launch={launch_mode} in_job={job_state()}')
                watcher = watch_exit(log)
                record(f'watcher pid={watcher.pid}')
            except (OSError, ValueError) as exc:
                record(f'watcher unavailable error={type(exc).__name__}')
        yield record
    except BaseException as exc:
        record(f'exit error={type(exc).__name__}')
        raise
    finally:
        if log is not None:
            try:
                log.close()
            except OSError:
                pass


def serve(path, background=False, digest=None, discard=None, idle=0, activity=(180, 5)):
    key = secrets.token_bytes(32)
    invoke = Dispatch(digest) if digest else cli
    with Server(Session({'check': CHECK}, invoke, session_path=path), key) as server:
        check_diagnostic_marker(path)
        # Binding succeeded. Only an explicit background launch can replace a stale key.
        if background and path.exists():
            check_session_file(path)
            fresh = path.with_name(path.name + '.' + secrets.token_hex(12))
            write_key(fresh, key)
            try:
                os.replace(fresh, path)
            finally:
                fresh.unlink(missing_ok=True)
        else:
            write_key(path, key)
        with lifecycle_log(path, idle, watch=background) as record:
            try:
                if discard:
                    adapter(digest, 'clear', discard)
                if not background:
                    print('Listening on Windows loopback. Ctrl+C to stop.', flush=True)
                server.timeout = 0.5
                with monitor_activity(server, path, digest, activity):
                    while not server.expired(idle):
                        server.handle_request()
            finally:
                path.unlink(missing_ok=True)
            record('exit idle_timeout' if server.idle_expired else 'exit stop')


def sdk_available():
    sdk = Path(os.environ['ProgramFiles(x86)'])/'Microsoft SDKs/Windows/v10.0A/bin/NETFX 4.8 Tools/x64'
    return (sdk/'TlbImp.exe').is_file()


def adapter_checks():
    # Client-side prerequisites only. They cannot establish how a running broker started.
    win = os.environ.get('WINDIR')
    return dict(build_script=(Path(__file__).resolve().parent/'windows/build.py').is_file(),
                tlbimp_x64=bool(os.environ.get('ProgramFiles(x86)')) and sdk_available(),
                framework64_csc=bool(win) and (Path(win)/'Microsoft.NET/Framework64/v4.0.30319/csc.exe').is_file(),
                ui_automation_core=bool(win) and (Path(win)/'System32/UIAutomationCore.dll').is_file())


# Bind build inputs to this release. Compile the verified snapshot, not the checkout.
RELEASE_120_INPUTS = {
    'Activity.cs': '3204734e41f9d4d5a460e24f9d95ba457cfefaceada0c8217284273741263e44',
    'Client.cs': 'ad70c103f1f5e97c3b09011b5fc1c291c2372ebad9fdc979495974efc48e35d8',
    'Dispatch.cs': '1ed3c64fb8ce14b5702354538702569f13241f6f05df349cb73dc33c24168753',
    'Draft.cs': 'a1fb1521c836d956d0b83617457dff6a575f03753bd882e768c708c3a9971fa6',
    'Focus.cs': '53d19bb3ab2c19ba97c8ebb196f010892a61a616f09c62b70346ed6126753430',
    'Native.cs': 'f926abe06172df8f1621907f2bdd4ec5d21d3ef64772c3293f7abf5623a06ae6',
    'TaskStore.cs': 'c9346a193ce316484dceda7b3760dd97ceaca6b880d807a508fcdc83ba16cb3b',
    'Ticket.cs': 'bec7c4e9ba25fd0978276b12a8f2626f89da4733b51fa6521aebd91c13cb5d09',
    'build.py': '68d3bc85aaf7f9d35eab403e65e6e4289446ea8ecbac87f4af6a572ab60de877',
}


# Keep the reviewed 1.2.0 archive usable until the diagnostic build is reviewed.
LEGACY_ADAPTER = '878f52540820aa81d02676af2755ace1d3f2876c155467b2246fe19145b50216'
INPUTS = {
    **RELEASE_120_INPUTS,
    'Diagnostics.cs': '2a2e08a9dceaa7ca3ae2115081e0866e3bde4b064260bfdde4243bdd9454a6b6',
    'Dispatch.cs': '1aea7ba75f9a4dcb28d4df29d45d7448513c191a1554b94e960cdb403397f47a',
    'Native.cs': 'd329b8450f1357d46e3da5dda55e00781c4a130d27b0c028dd94f6c879cb9405',
    'build.py': '748d949fe4f4f4b738d037afea1ff5ea1e745e7cd3f770f9b994a708192e11c9',
}


def snapshot(src, dst):
    for name, expected in INPUTS.items():
        data = (src/name).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError('Changed adapter source')
        (dst/name).write_bytes(data)


def build_adapter(src, sdk_dir=None):
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        snapshot(src, Path(folder))
        args = [sys.executable, '-I', str(Path(folder)/'build.py')]
        if sdk_dir is not None:
            args.extend(['--sdk-dir', str(sdk_dir)])
        return subprocess.check_output(args, timeout=60)


def build_digest(sdk_dir=None):
    output = build_adapter(Path(__file__).resolve().parent/'windows', sdk_dir)
    digest = output.strip().rpartition(b'\n')[2].decode('ascii')
    if not re.fullmatch('[a-f0-9]{64}', digest):
        raise ValueError('Invalid build digest')
    return digest


class StartupFailure(SystemExit):
    def __init__(self, reason, hint, **codes):
        super().__init__(hint)
        self.details = dict(state='start_failed', authenticated=False, can_submit=False,
                            reason=reason, hint=hint, **codes)


# Release maintainers pin BOTH values here after reviewing a Windows CI candidate.
# No trust input from the archive, environment, download site or mutable cache.
ADAPTER_VERSION = '1.3.1'
PACKAGE_SHA256 = '635854911472dcf277b5ffc6afd95653f18620546f4ac64d4293941e625687a7'
ADAPTER_SHA256 = '878f52540820aa81d02676af2755ace1d3f2876c155467b2246fe19145b50216'
MAX_PACKAGE = 8 * 1024 * 1024


def adapter_version(digest):
    return '1.2.0' if digest == LEGACY_ADAPTER else ADAPTER_VERSION


def adapter_manifest(digest):
    return dict(version=adapter_version(digest), protocol=2, target='win-x64-net48',
                sha256=digest, inputs=RELEASE_120_INPUTS if digest == LEGACY_ADAPTER else INPUTS,
                cli_sha256=SHA256)


def adapter_path(digest):
    return Path(os.environ['LOCALAPPDATA'])/'skydive-server'/(digest+'.exe')


def check_adapter_host():
    arch = os.environ.get('PROCESSOR_ARCHITEW6432') or os.environ.get('PROCESSOR_ARCHITECTURE', '')
    if arch.upper() != 'AMD64':
        raise StartupFailure('adapter_incompatible', 'Windows x64 is required.')
    import winreg
    key = r'SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full'
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as net:
        release, _ = winreg.QueryValueEx(net, 'Release')
    if not isinstance(release, int) or release < 528040:
        raise StartupFailure('adapter_incompatible', '.NET Framework 4.8 or later is required.')


def read_package(package, package_hash, digest):
    import io
    import zipfile
    with package.open('rb') as stream:
        data = stream.read(MAX_PACKAGE + 1)
    if len(data) > MAX_PACKAGE or hashlib.sha256(data).hexdigest() != package_hash:
        raise StartupFailure('package_invalid', 'Check the reviewed release ZIP and version.')
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sorted(archive.namelist()) != ['LICENSE', 'LICENSE.Wangnov', 'adapter.exe', 'manifest.json']:
                raise ValueError
            if any(i.compress_type != zipfile.ZIP_STORED or i.file_size > MAX_PACKAGE
                   for i in archive.infolist()):
                raise ValueError
            expected = json.dumps(adapter_manifest(digest), sort_keys=True).encode()
            if archive.read('manifest.json') != expected:
                raise StartupFailure('adapter_incompatible', 'Use the matching reviewed adapter release.')
            binary = archive.read('adapter.exe')
            if not binary or hashlib.sha256(binary).hexdigest() != digest:
                raise ValueError
            return binary
    except (zipfile.BadZipFile, ValueError, RuntimeError):
        raise StartupFailure('package_invalid', 'Invalid release contents.') from None


def install_binary(target, binary):
    import tempfile
    target.parent.mkdir(exist_ok=True)
    if target.resolve() != target.absolute():
        raise StartupFailure('adapter_invalid', 'Unexpected adapter link. Inspect the local cache.')
    if target.exists() and target.stat().st_size == len(binary) and target.read_bytes() == binary:
        return
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        staged = Path(folder)/'adapter.exe'
        staged.write_bytes(binary)
        os.replace(staged, target)


def resolve_adapter(package=None, local=False):
    try:
        try:
            check_adapter_host()
        except FileNotFoundError:
            raise StartupFailure('adapter_incompatible', '.NET Framework 4.8 is required.') from None
        if local:
            if not sdk_available():
                raise StartupFailure('sdk_missing', 'Local builds require the .NET Framework 4.8 SDK.')
            digest = build_digest()
        else:
            if not all(re.fullmatch('[a-f0-9]{64}', h or '') for h in (PACKAGE_SHA256, ADAPTER_SHA256)):
                raise StartupFailure('adapter_unpinned', 'Use a reviewed release with adapter pins.')
            digest = ADAPTER_SHA256
            if package is not None:
                binary = read_package(package, PACKAGE_SHA256, digest)
                install_binary(adapter_path(digest), binary)
        with verified(adapter_path(digest), digest):
            return digest
    except PermissionError:
        raise StartupFailure('access_denied', 'Adapter access denied. Stop without retrying.') from None
    except FileNotFoundError:
        raise StartupFailure('adapter_missing', 'Check the local package or install the matching adapter.') from None
    except (OSError, ValueError, subprocess.SubprocessError):
        raise StartupFailure('adapter_invalid', 'Check the verified package, cache or developer build.') from None


def elevate(discard=None, idle=0, activity=(180, 5), package=None, local=False):
    # Bind the elevated process to exactly the reviewed bytes at launch.
    source = Path(__file__).resolve()
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    exe = Path(sys._base_executable).resolve()
    options = ['--idle-seconds', str(idle), '--activity-timeout', str(activity[0]),
               '--activity-check-interval', str(activity[1])]
    options.extend(['--adapter', resolve_adapter(package, local)])
    if discard:
        options.extend(['--discard', discard])
    params = subprocess.list2cmdline(['-I', '-S', '-c', BACKGROUND_LOADER, str(source), digest,
                                     os.environ['LOCALAPPDATA'], 'initial', *options])
    shell = ctypes.WinDLL('shell32', use_last_error=True).ShellExecuteW
    shell.argtypes = [ctypes.c_void_p] + [ctypes.c_wchar_p]*4 + [ctypes.c_int]
    shell.restype = ctypes.c_ssize_t
    ctypes.set_last_error(0)
    result = shell(None, 'runas', str(exe), params, str(exe.parent), 0)
    if result <= 32:
        error = ctypes.get_last_error()
        codes = dict(shell_code=result, winerror=error or None)
        if error == 1223:
            raise StartupFailure('elevation_cancelled', 'Windows reported cancellation during elevation. Stop. Do not retry or bypass UAC.', **codes)
        if error == 5 or result == 5:
            raise StartupFailure('access_denied', 'Windows denied access. Stop. Do not retry or bypass UAC.', **codes)
        raise StartupFailure('launch_failed', 'Check Windows Python and launcher access. Do not retry or bypass UAC.', **codes)


def check_session_file(path):
    if path.resolve() != path.absolute() or not path.is_file() or path.stat().st_size != 32:
        raise SystemExit('Invalid or incomplete session file. Check startup and status. File preserved.')


@contextmanager
def startup_lock(path):
    # The OS releases this lock even if the launcher is interrupted.
    with path.with_suffix('.start.lock').open('a+b') as lock:
        lock.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit('Start already in progress. Wait for status.') from None
        yield


def available_port():
    with socket.socket() as probe:
        if os.name == 'nt':
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind(ADDRESS)
        except OSError:
            raise SystemExit('Port 47826 unavailable. Check for startup or another listener. No launch.') from None


def start(path, discard=None, idle=0, activity=(180, 5), package=None, local=False):
    with startup_lock(path):
        key = None
        if path.exists():
            check_session_file(path)
            key = path.read_bytes()
            try:
                reply = request(key, 'queue')
            except ConnectionRefusedError:
                print('Stale session suspected. Check any outstanding desktop work before submitting.',
                      file=sys.stderr)
            except (OSError, ValueError, EOFError):
                raise SystemExit('Cannot authenticate listener on port 47826. Check status and port owner. Session preserved.') from None
            else:
                if reply.get('state') != 'queue' or discard:
                    raise SystemExit('Existing session. Check status before recovery.')
                return 'already_running'
        check_diagnostic_marker(path)
        available_port()
        print('Local session key holders can request desktop actions.', file=sys.stderr)
        elevate(discard, idle, activity, package, local)
        for _ in range(150):
            # The new listener binds before publishing its key. Never challenge
            # it with the stale key or retry a genuine authentication failure.
            try:
                candidate = path.read_bytes()
                if len(candidate) == 32 and candidate != key:
                    if request(candidate, 'queue').get('state') == 'queue':
                        return 'started'
            except (ConnectionRefusedError, PermissionError, FileNotFoundError):
                pass
            except (ValueError, OSError, EOFError):
                raise SystemExit('Startup authentication failed. Check status and port 47826.') from None
            time.sleep(0.1)
        raise StartupFailure('startup_unconfirmed', 'Check status once without relaunching. If unresolved, inspect port 47826 and outstanding work.')


def read_task(stream):
    task = stream.read(4097).decode('utf-8').removesuffix('\n').removesuffix('\r')
    if not valid_task(task):
        raise ValueError('Invalid stdin task')
    return task


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument('action', choices=[*DIAGNOSTICS, 'install-adapter', 'start', 'stop', 'queue', 'background', 'serve', 'status', 'prepare', 'wait', 'list', 'run', 'submit', 'result', 'restore'])
    parser.add_argument('name', nargs='?')
    parser.add_argument('--stdin', action='store_true')
    parser.add_argument('--idle-seconds', type=int, default=0,
                        help='0 keeps the server running (default), 60-86400 enables idle expiry')
    parser.add_argument('--activity-timeout', type=int, default=180)
    parser.add_argument('--activity-check-interval', type=int, default=5)
    parser.add_argument('--adapter', help=argparse.SUPPRESS)
    parser.add_argument('--discard', help='Clear only an explicitly identified unsent ticket at startup')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--install-from', type=Path, metavar='ZIP', help='Install a reviewed local adapter ZIP')
    mode.add_argument('--build-local', action='store_true', help='Developer SDK build for this start only')
    args = parser.parse_args()
    if args.build_local and args.action != 'start':
        parser.error('--build-local requires start')
    if args.install_from and args.action not in ('install-adapter', 'start'):
        parser.error('--install-from requires install-adapter or start')
    if args.action == 'install-adapter' and not args.install_from:
        parser.error('Expected install-adapter --install-from ZIP')
    args.activity = (args.activity_timeout, args.activity_check_interval)
    if not 1 <= args.activity_check_interval <= 60 or not 0 <= args.activity_timeout <= 86400:
        parser.error('Activity timeout must be 0-86400 and interval 1-60 seconds')
    if args.idle_seconds and not 60 <= args.idle_seconds <= 86400:
        parser.error('Idle timeout must be 0 or between 60 and 86400 seconds')
    if args.stdin:
        if args.action != 'submit' or args.name is not None:
            parser.error('Use submit --stdin without a positional task')
        args.name = read_task(sys.stdin.buffer)
    if args.adapter and args.action != 'background':
        parser.error('Internal adapter option')
    if args.discard and (args.action not in ('start', 'background') or not re.fullmatch('ZK[0-9]{6}', args.discard)):
        parser.error('Invalid recovery ticket')
    if os.name != 'nt':
        parser.error('Run via Windows Python, including from WSL')
    path = Path(os.environ['LOCALAPPDATA'])/'skydive-server.session'
    if args.action == 'background':
        if not ctypes.windll.shell32.IsUserAnAdmin():
            raise SystemExit('Administrator approval required')
        if not re.fullmatch('[a-f0-9]{64}', args.adapter or ''):
            parser.error('Missing adapter digest')
        with verified(adapter_path(args.adapter), args.adapter):
            pass
        serve(path, background=True,
              digest=args.adapter, discard=args.discard, idle=args.idle_seconds, activity=args.activity)
        return
    if args.action == 'serve':
        if args.name:
            parser.error('Unexpected argument')
        serve(path, idle=args.idle_seconds, activity=args.activity)
        return
    if bool(args.name) != (args.action in ('run', 'submit', 'result', 'restore')):
        parser.error('Expected run NAME, submit TASK, result ID, restore ID, status or list')
    if args.action == 'submit' and not valid_task(args.name):
        parser.error('Expected one trimmed printable task of 1 to 800 UTF-16 units')
    sys.stdout.reconfigure(encoding='utf-8')
    return client(path, args)


def probe_denied(stage):
    # OSError text may contain a private path. Never classify denied access as offline.
    print(json.dumps(dict(state='access_denied', authenticated=False, can_submit=False,
                          reason='access_denied', stage=stage,
                          hint='Stop. Do not start the server, change permissions or retry.')))
    return 1


def client(path, args):
    if args.action == 'diagnose-write':
        # Also protect callers using this client with an older broker.
        print(json.dumps(dict(state='refused', reason='write_disabled')))
        return 2
    probe = args.action in ('status', 'list')
    startup = None
    if args.action in ('start', 'install-adapter'):
        try:
            package = getattr(args, 'install_from', None)
            if args.action == 'install-adapter':
                digest = resolve_adapter(package)
                print(json.dumps(dict(state='installed', version=adapter_version(digest), sha256=digest)))
                return 0
            startup = start(path, args.discard, args.idle_seconds, getattr(args, 'activity', (180, 5)),
                            package, getattr(args, 'build_local', False))
        except StartupFailure as failure:
            if args.action == 'install-adapter':
                failure.details['state'] = 'install_failed'
            print(json.dumps(failure.details))
            return 1
        args.action = 'status'
    if args.action == 'stop' and not path.exists():
        print(json.dumps(dict(state='already_stopped')))
        return
    try:
        key = path.read_bytes()
    except PermissionError:
        if not probe:
            raise
        return probe_denied('session_file')
    except FileNotFoundError:
        if not probe:
            raise
        print(json.dumps(dict(state='offline', authenticated=False, can_submit=False,
                              reason='missing_session_key', hint='No session key. Before submission only, run start once if permitted and not already attempted. Never retry or bypass denial or cancellation.')))
        return 2
    if len(key) != 32:
        raise ValueError('Missing session key')
    if args.stdin and request(key, 'status').get('guarded') is not True:
        raise SystemExit('Standard input requires the guarded adapter')
    try:
        response = request(key, ' '.join(filter(None, [args.action, args.name])))
    except PermissionError:
        if not probe:
            raise
        return probe_denied('broker_request')
    except ConnectionRefusedError:
        if not probe:
            raise
        print(json.dumps(dict(state='offline', authenticated=False, can_submit=False,
                              reason='connection_refused', hint='Connection refused. Before submission only, run start once if permitted and not already attempted. Never retry or bypass denial or cancellation.')))
        return 2
    response['authenticated'] = True
    if args.action == 'status' and response.get('reason') == 'adapter_missing':
        response['client_adapter_checks'] = adapter_checks()
    if args.action in ('status', 'prepare', 'wait') and 'reason' not in response:
        # A running server may predate the recovery protocol.
        if response.get('state') == 'busy':
            response.update(reason='busy', hint=HINTS['busy'])
        elif response.get('state') == 'cli_error':
            response.update(reason='inspection_failed', hint=HINTS['inspection_failed'])
        elif response.get('can_submit') is not True or response.get('composer') is False:
            response.update(can_submit=False, reason='legacy_server', hint='기존 서버입니다. Skydive를 직접 열고 기존 작업 확인 후 서버를 업데이트하세요.')
    if response.get('state') == 'not_ready' and 'reason' not in response:
        nested = response.get('status', {})
        nested.pop('hint', None)
        response.update(reason='legacy_server', hint='기존 서버입니다. 먼저 Skydive 창을 열고 서버 버전을 확인하세요.')
    if startup:
        response['server'] = startup
    if args.action == 'stop' and response.get('state') == 'stopping':
        if response.get('running'):
            print(json.dumps(response))
            return 0
        for _ in range(50):
            if not path.exists():
                print(json.dumps(dict(state='stopped')))
                return
            time.sleep(0.1)
        raise SystemExit('Stop unconfirmed')
    print(json.dumps(response, ensure_ascii=False))
    if args.action in DIAGNOSTICS:
        return 0 if response.get('state') == 'diagnostic' else 2
    if args.action in ('prepare', 'wait'):
        return 0 if response.get('can_submit') is True else 2
    if args.action == 'restore':
        return 0 if response.get('state') == 'restored' else 2
    if args.action in ('run', 'submit', 'result'):
        return 0 if response.get('state') == 'result' else 2
    return 0 if response.get('state') in ('jobs','queue') or 'ready' in response or (
        args.action == 'status' and response.get('state') == 'busy') else 2


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, ValueError, EOFError, subprocess.SubprocessError) as error:
        sys.exit(f'{type(error).__name__}: check session and CLI. Never repeat uncertain work.')
