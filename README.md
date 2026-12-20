# skydive-server

[한국어 안내](README.ko.md) · [Security](SECURITY.md) · [MIT license](LICENSE)

A local Windows session broker for [Wangnov Skydive CLI v0.3.0](https://github.com/Wangnov/skydive-cli/releases/tag/v0.3.0). Multiple terminal clients can share one interactive desktop session. The server serializes requests and matches each result to a ticket. WSL clients explicitly invoke Windows Python.

This is an independent community project. It is unaffiliated with OpenAI and Wangnov. It relies on Windows UI Automation and an internal local task database. App updates may break it. Check the terms that apply to your account and use it only on desktops you are authorized to control.

**Read [SECURITY.md](SECURITY.md) before starting.** Only use a trusted, single-user machine. All processes able to read the session key share access. Dynamic mode lets them request desktop actions. Do not expose the port, use a shared account, or let untrusted agents edit the installation.

## Requirements

- Windows 10 22H2 or later, x64, Python 3.10+, .NET Framework 4.8, and an unlocked desktop with Skydive set up. Windows ARM, native Linux and macOS servers are unsupported.
- Review the upstream Windows release and verify its checksum. Install its executable as `$HOME/.local/bin/skydive.exe`. The broker checks its pinned SHA-256 before each use.
- For guarded draft handling and standard input, install the Windows .NET Framework 4.8 SDK with x64 TlbImp and the Framework64 C# compiler. The launcher checks the bundled sources before building the adapter locally. No third-party Python packages are required.
- WSL only requires interop, wslpath, Windows uv.exe on PATH and a Windows uv installation of apm-cli providing Python. Run `sh ./wsl-client.sh` followed by the same arguments as the Python entry point.

## First run

Start in a reviewed, clean release directory. Use a trusted Python interpreter. In a normal Windows PowerShell terminal:

```powershell
python -I skydive_server.py start
python -I skydive_server.py list
python -I skydive_server.py status
```

Approve the Windows UAC prompt yourself. Only start requests elevation. It starts a background process with a single check job. It does not submit a task. For foreground use without elevation, use `serve --check-only` and stop with Ctrl+C. If access is denied, leave security settings intact. An existing session keeps its mode until stopped.

Hide sensitive windows. Only when ready and result_store are true and draft and blocked are false, optionally run the following once. It can consume account allowance.

```powershell
python -I skydive_server.py run check
python -I skydive_server.py stop
```

Expected result: state=result, request_matched=true and text=SKY-SERVER-7391. Verify real desktop outcomes independently. On uncertain delivery use `result ID` with the original ticket. Never resubmit automatically. A disconnected client may leave a task running. Stop waits for the current request and cannot cancel work already submitted to Skydive.

## Choose a session policy

- Default: only the check job. Add reviewed, repeatable jobs at startup with `--job title "Read the current window title"`. Use `run title` later. Jobs are shared.
- Dynamic: explicitly opt in with `start --dynamic --idle-seconds 600`. Each authenticated client can use `submit "Read the active window title"`. No per-request consent dialog is provided. Use only on a fully trusted host.
- With guarded=true, use `sh ./wsl-client.sh submit --stdin < request.txt` to keep the task out of client and adapter arguments. Input is one trimmed printable UTF-8 line, up to 800 UTF-16 units, with no leading hyphen. Avoid secrets even with stdin.
- Default idle expiry is one hour. Authenticated requests renew it. The allowed range is 60–86400 seconds. Stop explicitly after use.

Guarded mode uses CLI-compatible ticket creation, checked UI submission and CLI wait/result. It preserves unrelated drafts. To recover an identified unsent draft after shutdown, supply `--discard ID` at startup. This checks the task store and full draft hash. Without the SDK the server uses upstream run and cannot perform guarded cleanup. Stop pre-release servers with their matching clients before upgrading.

## Development

Run `python -B test_server.py` for mock and loopback tests. Windows also tests local file protection and mocked UAC arguments. Tests never dispatch desktop actions. Review [SECURITY.md](SECURITY.md) before reporting issues.

Project code is MIT licensed. Native.cs, Ticket.cs, TaskStore.cs and the adapted Client.cs derive from [Wangnov/skydive-cli v0.3.0](https://github.com/Wangnov/skydive-cli/tree/e05e76bd8ad1e4aeedc973cbb2748b1545a4ad5f/windows). Retain [the upstream MIT notice](windows/LICENSE.Wangnov) when redistributing. This repository contains no Skydive application or CLI binaries.

The GitHub Actions template is in [ci/checks.yml.example](ci/checks.yml.example). It is inactive until a maintainer with workflow permission places it at .github/workflows/checks.yml. It tests Windows and Linux and scans Git history with a pinned Gitleaks release.
