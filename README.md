# skydive-server

[한국어 안내](README.ko.md) · [Security](SECURITY.md) · [MIT license](LICENSE)

A local Windows session broker for [Wangnov Skydive CLI v0.3.0](https://github.com/Wangnov/skydive-cli/releases/tag/v0.3.0). Multiple terminal clients can share one interactive desktop session. The server serializes requests and matches each result to a ticket. WSL clients explicitly invoke Windows Python.

This is an independent community project. It is unaffiliated with OpenAI and Wangnov. It relies on Windows UI Automation and an internal local task database. App updates may break it. Check the terms that apply to your account and use it only on desktops you are authorized to control.

**Read [SECURITY.md](SECURITY.md) before starting.** Only use a trusted, single-user machine. All processes able to read the session key share access. They can all request desktop actions. Do not expose the port, use a shared account, or let untrusted agents edit the installation.

## Requirements

- Windows 10 22H2 or later, x64, Python 3.10+, .NET Framework 4.8, and an unlocked desktop with Skydive set up. Windows ARM, native Linux and macOS servers are unsupported.
- Review the upstream Windows release and verify its checksum. Install its executable as `$HOME/.local/bin/skydive.exe`. The broker checks its pinned SHA-256 before each use.
- Use the reviewed Windows adapter ZIP matching the installed skill. Normal startup needs no SDK or third-party Python packages.
- WSL only requires interop, wslpath, Windows uv.exe on PATH and a Windows uv installation of apm-cli providing Python. Run `sh ./wsl-client.sh` followed by the same arguments as the Python entry point.

## Install the Codex and Claude Code skill

Use a reviewed checkout containing `apm.yml` and [SKILL.md](.apm/skills/skydive-server/SKILL.md). Run the commands from its root. Skip this installation if agent-global-config already manages the skill. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) first. These examples use APM 0.35.0, which requires an absolute path for global installation. Skip the tool installation line if APM is already installed.

Check the Windows CLI with `Get-FileHash "$HOME/.local/bin/skydive.exe" -Algorithm SHA256` in PowerShell. The expected SHA-256 is `3dc872ace7e9eaa71798fb88b631ae658bb73e66e996f807b3610a531729f5c1`.

### Windows PowerShell

```powershell
uv tool install apm-cli==0.35.0
apm --version
apm install -g "$($PWD.Path)" --target codex,claude
Test-Path "$HOME/.agents/skills/skydive-server/SKILL.md"
Test-Path "$HOME/.claude/skills/skydive-server/SKILL.md"
```

Both checks should return `True` for the default directories.

### WSL

Install uv on both hosts. First run `uv tool install apm-cli==0.35.0` in Windows PowerShell to supply the Windows interpreter. Make sure WSL can run `uv.exe tool dir` and `wslpath`. In the WSL checkout run the following commands.

```sh
uv tool install apm-cli==0.35.0
apm --version
apm install -g "$PWD" --target codex,claude
ls ~/.agents/skills/skydive-server/SKILL.md ~/.claude/skills/skydive-server/SKILL.md
```

## Install the guarded adapter once

Server 1.4.0 pins adapter 1.2.0 (protocol 2) from [Windows CI run 51397813657](https://github.com/ch-jwoo/skydive-server/actions/runs/51397813657). From the approved distribution or the CI artifact, save the inner `skydive-adapter-1.2.0-win-x64-net48.zip` unchanged. The launcher verifies both the ZIP and executable against the reviewed source pins.

From the reviewed Windows skill directory in PowerShell, check `status` first. If offline, with no outstanding work or previous launch attempt, install and start in one command. Approve UAC yourself.

```powershell
$py = Join-Path (uv tool dir) 'apm-cli/Scripts/python.exe'
$zip = Join-Path $HOME 'Downloads/skydive-adapter-1.2.0-win-x64-net48.zip'
& $py -I ./skydive_server.py start --install-from $zip
```

For installation or repair only, use `& $py -I ./skydive_server.py install-adapter --install-from $zip` instead. This does not start or stop anything. The launcher validates the complete ZIP, manifest and executable, then atomically installs the executable under `%LOCALAPPDATA%/skydive-server/<sha256>.exe`. Reinstalling identical bytes leaves the file untouched. Existing sessions are reused by `start` before installation. Never restart to replace an active session. Check `status` and `list`, resolve outstanding work and drafts, and coordinate any later shutdown.

Subsequent offline launches use plain `start` from Windows or WSL under the same Windows account. Sync and startup never fetch an adapter. Verify `authenticated=true` and `guarded=true`, then check `can_submit` separately. For `adapter_missing` or `adapter_invalid`, inspect the cache and repair only from the matching reviewed ZIP. For `package_invalid` or `adapter_incompatible`, check the release, Windows x64 and .NET Framework 4.8 runtime. No automatic build or fallback occurs. Stop on access denial or cancellation.

### Maintainers and developers

Only `start --build-local` opts into building verified sources for that launch with the .NET Framework 4.8 SDK, x64 TlbImp and Framework64 C# compiler. Use a trusted local checkout. A developer build never changes the release pins.

For an isolated review build, `python -B release_adapter.py --sdk-dir "C:\review\sdk\x64"` accepts an absolute directory containing Microsoft .NET Framework 4.8 SDK x64 `TlbImp.exe` 4.8.3928.0. Verify its Microsoft signature first. The builder checks the file against the SHA-256 in `windows/build.py` and stages only that file. The option does not change the SDK lookup for `start --build-local` or authorize installation.

1. Review the source, adapter version, protocol and pinned inputs. Run the checks workflow manually at that revision. Windows runs `python -B release_adapter.py` and must build successfully. Retrieve the inner ZIP from the commit-specific artifact. CI only stages a candidate.
2. Verify the run, commit, compiler environment, manifest, licenses and both SHA-256 values independently. Review the actual binary. Pin that ZIP and executable as `PACKAGE_SHA256` and `ADAPTER_SHA256` in `skydive_server.py`. Run `python -B test_package.py --refresh` and `python -B -m unittest discover`. Test installation on a clean Windows x64 host without the SDK. Publish only the exact reviewed ZIP with the approved source release. Rebuilds can produce different bytes.
3. Review the final revision and file hashes separately in agent-global-config before changing its checkout pins. Keep binary files and downloads out of APM and normal sync.

## Session diagnostics

For Windows and the WSL client, `status` and `list` distinguish a denied session file read (`stage=session_file`) from a denied broker request (`stage=broker_request`). On `state=access_denied`, stop without changing permissions, starting the server or retrying.

If `status` reports `adapter_missing`, inspect `client_adapter_checks`. These flags describe the client's local build prerequisites. A false `tlbimp_x64` means the launcher could not find the .NET Framework 4.8 SDK tool at `Microsoft SDKs/Windows/v10.0A/bin/NETFX 4.8 Tools/x64/TlbImp.exe` under Program Files (x86). The running broker keeps its current mode. Resolve outstanding work before arranging any restart with the user.

A missing session key cannot establish a previous UAC cancellation. After a start attempt, use its JSON output and do not relaunch. For `start_failed`, stop on `elevation_cancelled` (Windows error 1223) or `access_denied` without bypassing UAC. For `launch_failed`, check Windows Python and file access. For `startup_unconfirmed`, check `status` once, then inspect port 47826 and outstanding work if unresolved.

Both skill paths should appear. Installation leaves the server stopped if offline. Open a new Codex or Claude Code session and try “Use Skydive to read the current window title once.” A real task can consume account allowance. Before submission, if `status` or `list` reports `state=offline` (missing session key or connection refused, including WinError 10061), the skill tries `start` once if permitted before switching tools. Busy, timeout and authentication errors do not trigger startup. Check the returned status before submitting. Stop on denial or cancellation. If startup is unavailable and the task is definitely unsent, explain and use permitted computer use subject to user restrictions. Never replay uncertain work through another tool. Approve Windows UAC yourself. For manual checks in WSL use `sh ./wsl-client.sh status` or `sh ./wsl-client.sh start`.

## Connection and UI recovery

Use `status`, `start` once only if offline, then `submit "TASK"` once. `authenticated` confirms the broker connection, `ui_access` reports the app's Windows UIAccess token, `composer` reports editor detection, and `accepting` describes queue admission. Use `can_submit` for immediate readiness. The upstream CLI can report `ready=true` with a collapsed panel.

On a ready guarded editor, `submission_mode=invoke` means the adapter found a unique UI Automation send button in the same window. It uses SetValue and invokes that button once without requesting keyboard focus. The application itself may still change focus. If invocation is uncertain, check only the ticket. Never send Enter as a retry.

With `submission_mode=idle_focus` the editor needs a foreground check and targeted Enter. Opening the app, expanding its panel and focus-based dispatch each wait up to ten seconds for three seconds without input. `user_active` stops the attempt before sending. If input resumes after writing, preserve the editor and check the ticket. Focus return after dispatch is best effort and requires the original window, no intervening input and Skydive still in front. Windows may refuse it. The idle check samples only input timing and held modifiers or mouse buttons.

Guarded submission rechecks transient UI failures before creating a ticket. It can activate the official app when only its taskbar window remains and invoke an identified panel button, each at most once. Read `reason` and the Korean `hint` on failure. An unrecognized editor suggests a possible UI change. Avoid guessing controls or clearing drafts.

The broker's argument-free `prepare` runs recovery without submitting. `wait` only observes. Both exit successfully only for `can_submit=true`. Polling lasts about five seconds plus individual probes. A busy broker can add five seconds to `wait`. These commands differ from the upstream CLI's task preparation and ticket wait. Use `result ID` for uncertain delivery and never replay it. For `legacy_server`, resolve all work and check other sessions before stopping the old broker and starting the updated package.

## First run

Start in a reviewed, clean release directory. Use a trusted Python interpreter. In a normal Windows PowerShell terminal:

```powershell
python -I skydive_server.py start
python -I skydive_server.py list
python -I skydive_server.py status
```

Approve the Windows UAC prompt yourself. Only start requests elevation. It starts a background process that accepts tasks immediately. It does not submit a task. For foreground use without elevation, use `serve` and stop with Ctrl+C. If access is denied, leave security settings intact.

Hide sensitive windows. Only when can_submit is true, optionally run the following once. It can consume account allowance.

```powershell
python -I skydive_server.py run check
python -I skydive_server.py stop
```

Expected result: state=result, request_matched=true and text=SKY-SERVER-7391. Verify real desktop outcomes independently. On uncertain delivery use `result ID` with the original ticket. Never resubmit automatically. A disconnected client may leave a task running. Stop waits for the current request and cannot cancel work already submitted to Skydive.

## Shared session

- Every authenticated client can use `submit "Read the active window title"` immediately after startup. There is no per-request consent dialog.
- With the Windows UI adapter, `start --activity-timeout 180 --activity-check-interval 5` checks for activity every five seconds by default. Set `--activity-timeout 0` to disable app control. Restart the broker to change settings. Without the adapter, including plain `serve`, automatic app control stays off.
- New tasks, command/result and user text records, broker jobs, and microphone sound renew the timer. Reasoning alone does not. Running, queued or unresolved jobs, unfinished task records, drafts and uncertain observations prevent automatic action. This also applies to manually opened sessions.
- For an observable voice session, Windows capture session ownership and microphone use must agree. Two input peaks of at least 2% within a sampling window count as sound. This detects level, not speech. Noise may extend the timer and very quiet speech may be missed. No recording is made. After three minutes of observed silence and no task activity the adapter requests Stop once, then checks the session and microphone up to three times. The timer runs only during confirmed Skydive microphone capture. When capture stops, the timer resets. The broker never closes the window or kills Skydive. Hidden or minimized UI may prevent verification. Billing cannot be inferred from these checks.
- `%LOCALAPPDATA%\skydive-activity.log` retains up to 1 MiB of UTC events and repeat counts. Look for `halt_confirmed` (Stop followed by microphone off), `microphone_off` (no Skydive capture), `*_unconfirmed` or `protected_*`. It omits task text, identifiers and audio.
- With guarded=true, use `sh ./wsl-client.sh submit --stdin < request.txt` to keep the task out of client and adapter arguments. Input is one trimmed printable UTF-8 line, up to 800 UTF-16 units, with no leading hyphen. Avoid secrets even with stdin.
- By default the server runs until you issue `stop` (`--idle-seconds 0`). To enable automatic shutdown, use `start --idle-seconds 600` (60–86400 seconds). Jobs and restores reset the timer. Read-only checks do not. Changes take effect on the next launch.
- Each run writes UTC start and exit events to a new `%LOCALAPPDATA%\skydive-server-*.log` when possible. Only the latest 32 runs are kept (up to 512 bytes each). When allowed, `start` launches the broker outside the inherited Windows job. Logs show the launch mode and actual job membership (`in_job`). On failure the original process continues with `launch=fallback_<error code>`. For `start`, a separate Windows process records `process_exit` with the exit code in decimal and hex. A missing broker `exit` before `process_exit` suggests interrupted cleanup, even with code zero. The code cannot identify who stopped the process. Killing both processes or shutting down Windows can leave the log incomplete.

Guarded mode uses CLI-compatible ticket creation, checked UI submission and CLI result polling. It preserves unrelated drafts. To recover an identified unsent draft after shutdown, supply `--discard ID` at startup. This checks the task store and full draft hash. Plain foreground `serve` uses upstream run and cannot perform guarded cleanup. Guarded startup never falls back to this mode. Stop pre-release servers with their matching clients before upgrading.

## Development

Run `python -B test_server.py` for mock and loopback tests. Windows also tests local file protection and mocked UAC arguments. Tests never dispatch desktop actions. Review [SECURITY.md](SECURITY.md) before reporting issues.

Project code is MIT licensed. Native.cs, Ticket.cs, TaskStore.cs and the adapted Client.cs derive from [Wangnov/skydive-cli v0.3.0](https://github.com/Wangnov/skydive-cli/tree/e05e76bd8ad1e4aeedc973cbb2748b1545a4ad5f/windows). Retain [the upstream MIT notice](windows/LICENSE.Wangnov) when redistributing. This repository contains no Skydive application or CLI binaries.

[GitHub Actions](.github/workflows/checks.yml) tests Windows and Linux and scans Git history with a pinned Gitleaks release on pushes and pull requests.

## Inspect UI Automation without submitting

Use a separately approved, reviewed 1.3.1 server and adapter together. Release hashes still select 1.2.0. An older broker may return `denied`. A new broker with the old adapter returns `legacy_adapter`. Stop on denial.

Once approved, run `sh ./wsl-client.sh diagnose` in WSL. This reads the current panel without activating, expanding, editing, invoking or creating a ticket. Inspect `before.editor`, `value_pattern`, `hidden_edits` and `other_edit`. Partial button matches appear in `id_only` and `name_only`. Check `send`, `enabled`, `invoke` and the normal predicate `direct`. The two scans are non-atomic. Pattern availability cannot establish successful writing or submission.

Stop on input, changed or unknown focus, denial, timeout or disconnect. Sampling about every 15 ms can miss brief transitions. Concurrent typing is unverified. Value comparison and replacement are non-atomic so `diagnose-write` is disabled. Do not use the 1.3.0 prototype. Never retry, delete or submit with uncertain work. Even the simulated atomic provider records `skydive-server.diagnostic-pending` beside the session before any attempt. Keep it until the server is offline and the user explicitly confirms the editor and outstanding work have been checked. There is no automatic reset.

## Working with an existing draft

Use `can_submit` from status. In guarded mode an idle composer containing a stable text draft can accept a task even if the underlying CLI reports ready=false. The same rule applies to a draft revealed by reopening or expanding the panel. `status`, `wait` and `prepare` leave the text untouched. Only dispatch replaces it after checking the editor and text for changes. It saves text to a per-ticket Windows DPAPI file, verifies the copy, replaces the text with the new request and submits only that request. After a matched success, default `submit` deletes only that ticket’s authenticated backup (`draft_cleanup=discarded`, or `no_backup` if none existed). It never writes back to the editor on success. Unconfirmed delivery keeps the backup and blocks further submissions. A matched failure retains the safe restoration path. Formatting, selection and attachments are outside the text-only guarantee. Avoid typing into the composer during dispatch.

Before the first write, `draft_text_changed` means the same editor returned a different value. It cannot establish who changed it. `editor_collapsed`, `editor_replaced`, `editor_unavailable` and `editor_busy` describe UI state only. Earlier `draft_changed` responses combined these cases. Preserve new input and never retry automatically. `queue_wait_ms` excludes adapter dispatch time.

If another draft appears, the server preserves the newer text. For `restore_pending` or interrupted execution, inspect the task first. After resolving any outstanding submission, use `restore ID` on an idle, empty composer. This does not submit anything. Retain the ID. If guarded mode is unavailable, a draft still blocks submission.

An explicit `run check-draft` submits one harmless check. With an empty composer it temporarily seeds a test draft, verifies restoration and clears only its marker. With a real draft it restores that draft. Check draft_cleanup for restored or test_restored_and_cleared.

## Queue and usage limits

Start the shared server with `sh ./wsl-client.sh start`. When status reports `state=busy`, `running=true` and `accepting=true`, submit once to join the queue.
Give each task a stopping condition, e.g. “Read the title once, report it and finish. Do not monitor.”
Submit once per client and keep the connection open. Authenticated jobs run in FIFO order.
Use `queue` (WSL: `sh ./wsl-client.sh queue`) to inspect running and queued counts.
Up to 16 jobs can wait for up to 15 minutes. Disconnected waiters are skipped.
Each completed job returns its result, request_id and queue_wait_ms to its caller.

Report completion immediately. For a delayed result the server checks only the same ticket
until about three minutes pass without observed progress, subject to CLI latency. Report uncertainty to the
caller with the ticket if available. Use `result ID` to resolve it. Never resubmit.
If the desktop task shows no progress for three minutes, verify it and stop it in the app.
Idle expiry and `stop` cannot cancel desktop work or guarantee usage has ended.
Stop the server only when no one needs it, running is false and queued is zero.
Stopping rejects waiting jobs.

Guarded submissions use read-only local history metadata for the matched task.
Only a new high in the aggregate revision count of reasoning, command and
command-result events renews the three-minute timer. The server does not
return or log event contents. progress_updates counts observed increases.
Other jobs, polling and a static working indicator do not renew the timer.
Without the adapter or readable events, silence is measured from the last observed
increase or the submission attempt. Even a long silent command can return
unconfirmed with idle_timeout=true. This neither cancels desktop work nor
changes queue expiry or --idle-seconds.

## Maintain the APM package

Edit `.apm/skills/skydive-server/SKILL.md` here. Refresh packaged runtime copies with `python -B test_package.py --refresh` and run `python -B -m unittest discover` before release.

## Startup recovery

`start` authenticates the existing server. After a refused connection and a free port check, the replacement server must bind before replacing the stale key. Concurrent starts, invalid files, failed authentication and occupied ports block a second launch. Check status and the owner of port 47826. Leave the session file intact. Check outstanding work in the app before continuing. Never replay an uncertain submission.
