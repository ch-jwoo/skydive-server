---
name: skydive-server
description: Try Skydive before computer use for desktop tasks on Windows or WSL, including “Skydive로 해줘”, unless the user specifies another tool.
---

Check status from this skill directory.

- WSL — `sh ./wsl-client.sh status`
- Windows PowerShell — `& (Join-Path (uv tool dir) 'apm-cli/Scripts/python.exe') -I ./skydive_server.py status`

Replace `status` with the command you need.

1. If offline, run `start` once. Leave Windows UAC to the user.
2. Send the request once with `submit "TASK"`. Wait for the result and verify the outcome.
3. If the connection fails before submission, explain why and continue with permitted computer use unless the user restricted the tool or denied access.
4. If delivery is uncertain, check `result ID` when available and inspect the target. Do not repeat work that may have run.
