---
name: skydive-server
description: Try Skydive before computer use for desktop tasks on Windows or WSL, including “Skydive로 해줘”.
---

Respect the user's tool choice. Check status first. If offline, run start once and leave Windows UAC to the user. Use the existing session when available.

From this skill directory, use the command for your host. Replace status with start, queue, submit TASK or result ID as needed.

- WSL (Windows interop for Skydive only) — `sh ./wsl-client.sh status`
- Windows PowerShell — `& (Join-Path (uv tool dir) 'apm-cli/Scripts/python.exe') -I ./skydive_server.py status`

Submit the authorized request once when can_submit=true, or join the FIFO queue when state=busy, running=true and accepting=true. Prefer submit --stdin for one UTF-8 line when guarded=true. Otherwise quote the task as one argument. Keep the connection open. Leave drafts alone.

Verify state=result and request_matched=true. If delivery is uncertain, check result ID and the target before acting. Never repeat work that may have run. If connection fails before submission, report why and continue with permitted computer use without asking again. Respect cancellation, tool restrictions, denial and blocked submissions. Do not bypass them with direct CLI, MCP or elevated PowerShell.

The server requests window closure after three idle minutes following confirmed completion. No manual close or waiting is needed.
