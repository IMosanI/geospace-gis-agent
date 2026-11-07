#!/usr/bin/env bash
set -euo pipefail
geospace_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export GEOSPACE_RUNTIME_ROOT="${GEOSPACE_RUNTIME_ROOT:-$geospace_dir/plugins/dsh-geospace/dist/runtime/linux-arm64}"
exec node "$geospace_dir/apps/geospace-web/scripts/start.mjs"
