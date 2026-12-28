#!/usr/bin/env bash
# Opt-in source-tree launcher. Never write to the default GeoSpace configuration.
set -euo pipefail
plugin="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd -- "${GEOSPACE_SOURCE_ROOT:-$plugin/../..}" && pwd)"
python="$root/.venv/bin/python"
if [[ ! -x "$python" || ! -f "$root/scripts/dev_web.py" ]]; then
  echo "未找到 GeoSpace 源码和虚拟环境，请设置 GEOSPACE_SOURCE_ROOT。" >&2
  exit 1
fi
# Also support GeoSpace's local development tool directory.
for tools in "$root"/.deploy-tools "$root"/../work/tools; do
  for bin in "$tools"/node-v24*/bin "$tools"/uv/uv-*/; do
    if [[ -x "$bin/node" || -x "$bin/uv" ]]; then export PATH="$bin:$PATH"; fi
  done
done
if [[ "${1:-}" == --prepare ]]; then
  shift
  "$python" "$plugin/setup_slimsam.py"
  npm --prefix "$root/apps/geospace-web" run build
else
  "$python" "$plugin/setup_slimsam.py" --check
fi
export GEOSPACE_PLUGIN_DIRS="$plugin${GEOSPACE_PLUGIN_DIRS:+:$GEOSPACE_PLUGIN_DIRS}"
exec "$python" "$root/scripts/dev_web.py" "$@"
