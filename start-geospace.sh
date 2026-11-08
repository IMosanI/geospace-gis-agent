#!/usr/bin/env bash
set -euo pipefail
geospace_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
case "$(uname -m)" in aarch64|arm64) geospace_arch=arm64;; x86_64|amd64) geospace_arch=x64;; *) echo 'Unsupported runtime architecture' >&2; exit 1;; esac
case "$(uname -s)" in Linux) geospace_os=linux;; Darwin) geospace_os=darwin;; *) echo 'Use start.cmd on Windows' >&2; exit 1;; esac
geospace_platform="$geospace_os-$geospace_arch"
if [[ -z "${GEOSPACE_RUNTIME_ROOT:-}" && ! -f "$HOME/.geospace/runtimes/$geospace_platform/manifest.json" && -f "$geospace_dir/plugins/dsh-geospace/dist/runtime/$geospace_platform/manifest.json" ]]; then
  export GEOSPACE_RUNTIME_ROOT="$geospace_dir/plugins/dsh-geospace/dist/runtime/$geospace_platform"
fi
exec node "$geospace_dir/apps/geospace-web/scripts/start.mjs"
