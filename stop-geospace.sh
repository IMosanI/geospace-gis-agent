#!/usr/bin/env bash
set -euo pipefail
geospace_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
python3 - "$geospace_dir" <<'PY'
import os, signal, sys
from pathlib import Path
root = Path(sys.argv[1])
pid_file = root / '.state/geospace-web.pid'
if not pid_file.exists():
    print('没有后台启动记录；前台运行时请在对应终端按 Ctrl+C。')
    raise SystemExit(0)
pid = int(pid_file.read_text().strip())
try:
    command = Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
except FileNotFoundError:
    pid_file.unlink(missing_ok=True)
    print('GeoSpace 已停止。')
    raise SystemExit(0)
expected = str(root / 'apps/geospace-web/scripts/start.mjs').encode()
if expected not in command:
    raise SystemExit('进程与 GeoSpace 启动记录不匹配，未发送停止信号。')
os.kill(pid, signal.SIGTERM)
pid_file.unlink(missing_ok=True)
print('已请求停止 GeoSpace 及其 GIS 子服务。')
PY
