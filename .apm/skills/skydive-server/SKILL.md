---
name: skydive-server
description: Try Skydive before computer use for desktop tasks on Windows or WSL, including “Skydive로 해줘”, unless the user specifies another tool.
---

Check status from this skill directory.

- WSL — `sh ./wsl-client.sh status`
- Windows PowerShell — `& (Join-Path (uv tool dir) 'apm-cli/Scripts/python.exe') -I ./skydive_server.py status`

Replace `status` with the command you need.

If `status` or `list` returns `state=access_denied`, report the stage (`session_file` or `broker_request`) and stop. For `adapter_missing`, report the missing guarded adapter. False `client_adapter_checks` flags only concern developer builds. If start reports a missing, unpinned, invalid or incompatible adapter or package, stop and request a reviewed matching release. Never fetch, install or build an adapter automatically. Do not install tools or restart the broker automatically.

An offline probe cannot explain an earlier launch failure. Never repeat an attempted start for the same task. Report the original `start_failed` reason and hint. Stop on `elevation_cancelled` or `access_denied` without switching tools. For `startup_unconfirmed`, only recheck status once.

1. Before any submission, if `status` or `list` reports `state=offline` (missing session key or connection refused, including WinError 10061), run `start` once before switching tools if permitted. Use the same command above with `start` in place of `status`. Only the user may approve Windows UAC. Never retry or bypass denial or cancellation.
2. Check the status returned by `start`. Never start for busy, timeout, authentication or permission errors. If startup is unconfirmed, recheck `status` once without relaunching. Stop on unresolved authentication errors. Check outstanding work before submitting after a stale session.
3. `authenticated` confirms the broker connection. `ui_access` describes the app's UIAccess token. `accepting` describes queue capacity. Use `can_submit` for immediate readiness. If ready, running with queue space, or temporarily missing the composer in guarded mode with no draft or pending work, send `submit "TASK"` once. Wait for the result and verify the outcome. The broker can reopen Skydive and expand Control computer before sending. With guarded=true and can_submit=true, submit once even if a draft appears after expansion. The adapter replaces stable text with only the new request and discards the old draft backup after a matched success. It never restores the old text on success. Preserve newer input and check only the ticket on uncertain delivery. Never clear it manually or retry after changed input or uncertain delivery.
4. If `user_active` is reported, stop without forcing focus or retrying. The broker prefers a verified UI Automation send button. Panel activation, expansion and focus-based entry wait for an idle interval. After `input_resumed` or `editor_changed_after_write`, preserve input and check only the original ticket. For diagnostics only, `prepare` attempts safe UI recovery without creating a ticket. `wait` observes readiness without opening anything. Both take no arguments and succeed only with `can_submit=true`. Use the server wrapper, not the separate skydive.exe commands. For persistent failures, report `reason` and `hint`. Never click guessed controls, clear input or restart a busy server. For `legacy_server`, open Skydive manually and arrange an update once all work is resolved.
5. For `blocked`, `unconfirmed`, a disconnect or uncertain delivery, check `result ID` when available and inspect the target. A later offline probe proves nothing about earlier delivery. Never repeat possibly executed work through any tool. For `restore_pending`, preserve the ID and newer input. Use `restore ID` only after resolving delivery and confirming an idle empty composer.
6. If startup or recovery fails and the task is definitely unsent, explain why and continue with permitted computer use. Respect tool restrictions and access decisions. Stop on denial or cancellation.
