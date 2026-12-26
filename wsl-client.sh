#!/bin/sh
set -eu
case "${1:-}" in diagnose|diagnose-write|start|stop|queue|status|prepare|wait|list|run|submit|restore|result) ;; *) exit 2 ;; esac
path=$(wslpath -w "$(cd "$(dirname "$0")" && pwd)/skydive_server.py")
# Use Windows APM Python directly. Neither launch nor elevate a shell.
tools=$(uv.exe tool dir </dev/null)
tools=$(printf '%s' "$tools" | tr -d '\r')
python="$(wslpath -u "$tools")/apm-cli/Scripts/python.exe"
if [ ! -x "$python" ]; then
    echo "Windows APM Python unavailable. No fallback." >&2
    exit 1
fi
exec "$python" -I "$path" "$@"
