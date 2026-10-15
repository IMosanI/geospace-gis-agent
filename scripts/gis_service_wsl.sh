#!/usr/bin/env bash
# Keep a Windows wsl.exe session attached to the managed GIS process.
# A detached Linux process alone does not keep WSL running after its last client exits.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

if reply=$(./.venv/bin/python scripts/gis_service.py start "$@"); then
    printf '%s\n' "$reply"
else
    code=$?
    printf '%s\n' "$reply" >&2
    exit "$code"
fi

pid=$(printf '%s\n' "$reply" | ./.venv/bin/python -c 'import json, sys; print(json.load(sys.stdin)["pid"])')
# GNU tail exits when that process exits. The existing controller still owns stop/status.
exec tail --pid="$pid" --sleep-interval=1 -f /dev/null
