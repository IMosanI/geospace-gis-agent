#!/usr/bin/env bash
set -euo pipefail

geospace_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
workspace_root="$(cd -- "$geospace_dir/.." && pwd)"

env_file="${GEOSPACE_ENV_FILE:-$geospace_dir/.env.local}"
if [[ -f "$env_file" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$env_file"
  set +a
fi

python_bin="$geospace_dir/.venv/bin/python"
web_start_script="$geospace_dir/apps/geospace-web/scripts/start.mjs"
backend_port="${GEOSPACE_BACKEND_PORT:-8768}"
web_port="${GEOSPACE_PORT:-18780}"
web_host="${GEOSPACE_HOST:-127.0.0.1}"
backend_url="http://127.0.0.1:${backend_port}"
web_url="http://127.0.0.1:${web_port}/"

state_dir="$geospace_dir/.state/local"
log_dir="$state_dir/logs"
backend_pid_file="$state_dir/backend.pid"
web_pid_file="$state_dir/web.pid"
backend_log="$log_dir/backend.log"
web_log="$log_dir/web.log"

log() {
  printf '[GeoSpace] %s\n' "$*"
}

fail() {
  printf '[GeoSpace] 错误：%s\n' "$*" >&2
  if [[ ! -t 2 ]] && command -v notify-send >/dev/null 2>&1; then
    notify-send "GeoSpace 启动失败" "$*" >/dev/null 2>&1 || true
  fi
  exit 1
}

read_pid() {
  local file="$1"
  [[ -f "$file" ]] && tr -d '[:space:]' < "$file"
}

pid_matches() {
  local pid="$1"
  local marker="$2"
  local command_line
  [[ "$pid" =~ ^[0-9]+$ ]] || return 1
  kill -0 "$pid" 2>/dev/null || return 1
  [[ -r "/proc/$pid/cmdline" ]] || return 0
  command_line="$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true)"
  [[ "$command_line" == *"$marker"* ]]
}

http_ready() {
  "$python_bin" - "$1" <<'PY'
import sys
import urllib.request

try:
    with urllib.request.urlopen(sys.argv[1], timeout=1.5) as response:
        raise SystemExit(0 if 200 <= response.status < 400 else 1)
except Exception:
    raise SystemExit(1)
PY
}

port_open() {
  "$python_bin" - "$1" "$2" <<'PY'
import socket
import sys

try:
    with socket.create_connection((sys.argv[1], int(sys.argv[2])), timeout=0.5):
        raise SystemExit(0)
except OSError:
    raise SystemExit(1)
PY
}

validate_port() {
  local name="$1"
  local value="$2"
  [[ "$value" =~ ^[0-9]+$ ]] || fail "$name 必须是端口号"
  (( value >= 1 && value <= 65535 )) || fail "$name 超出端口范围"
}

select_node() {
  if [[ -n "${GEOSPACE_NODE_BIN:-}" ]]; then
    [[ -x "$GEOSPACE_NODE_BIN" ]] || fail "GEOSPACE_NODE_BIN 不可执行：$GEOSPACE_NODE_BIN"
    export PATH="$(dirname -- "$GEOSPACE_NODE_BIN"):$PATH"
  else
    local candidate
    for candidate in \
      "$workspace_root"/work/tools/node-v24*/bin \
      "$geospace_dir"/.deploy-tools/node-v24*/bin; do
      if [[ -x "$candidate/node" ]]; then
        export PATH="$candidate:$PATH"
        break
      fi
    done
  fi

  command -v node >/dev/null 2>&1 || fail "未找到 Node.js，请安装 Node.js 24 或设置 GEOSPACE_NODE_BIN"
  local node_major
  node_major="$(node -p "process.versions.node.split('.')[0]" 2>/dev/null || true)"
  [[ "$node_major" =~ ^[0-9]+$ ]] || fail "无法读取 Node.js 版本"
  (( node_major >= 24 )) || fail "GeoSpace 需要 Node.js 24 或更高版本，当前为 $(node --version)"
}

prepare_runtime() {
  [[ -x "$python_bin" ]] || fail "缺少 Python 虚拟环境：$python_bin"
  [[ -f "$web_start_script" ]] || fail "缺少 Web 启动入口：$web_start_script"
  validate_port GEOSPACE_BACKEND_PORT "$backend_port"
  validate_port GEOSPACE_PORT "$web_port"
  select_node

  export PYTHONPATH="$geospace_dir/backend${PYTHONPATH:+:$PYTHONPATH}"
  export GEOSPACE_BACKEND_PORT="$backend_port"
  export GEOSPACE_BACKEND_URL="$backend_url"
  export GEOSPACE_PORT="$web_port"
  export GEOSPACE_HOST="$web_host"
  export GEOSPACE_GEE_PROJECT="${GEOSPACE_GEE_PROJECT:-}"

  if [[ -z "${GEOSPACE_GEE_SITE:-}" ]]; then
    local candidate
    for candidate in "$geospace_dir"/.venv-gee/lib/python*/site-packages; do
      if [[ -d "$candidate/ee" ]]; then
        export GEOSPACE_GEE_SITE="$candidate"
        break
      fi
    done
  fi

  mkdir -p "$log_dir"
}

wait_for_http() {
  local url="$1"
  local pid="$2"
  local attempts=0
  while (( attempts < 120 )); do
    if http_ready "$url"; then
      return 0
    fi
    if ! kill -0 "$pid" 2>/dev/null; then
      return 1
    fi
    attempts=$((attempts + 1))
    sleep 0.5
  done
  return 1
}

launch_detached() {
  local pid_file="$1"
  local log_file="$2"
  shift 2

  rm -f "$pid_file"
  setsid -f bash -c '
    pid_file="$1"
    workdir="$2"
    shift 2
    cd "$workdir"
    printf "%s\n" "$$" > "$pid_file"
    exec nohup "$@"
  ' _ "$pid_file" "$geospace_dir" "$@" >> "$log_file" 2>&1 </dev/null

  local attempts=0
  while (( attempts < 60 )); do
    [[ -s "$pid_file" ]] && return 0
    attempts=$((attempts + 1))
    sleep 0.05
  done
  return 1
}

start_backend() {
  local pid
  pid="$(read_pid "$backend_pid_file" || true)"
  if pid_matches "$pid" "app.main:app"; then
    log "GIS 后端已在运行（PID $pid）"
    return 0
  fi
  rm -f "$backend_pid_file"

  if http_ready "${backend_url}/health"; then
    log "检测到已运行的 GIS 后端：$backend_url"
    return 0
  fi
  if port_open 127.0.0.1 "$backend_port"; then
    fail "GIS 端口 $backend_port 已被其他进程占用"
  fi

  printf '\n[%s] 启动 GIS 后端\n' "$(date '+%Y-%m-%d %H:%M:%S')" >> "$backend_log"
  launch_detached "$backend_pid_file" "$backend_log" \
    "$python_bin" -m uvicorn app.main:app --host 127.0.0.1 --port "$backend_port"
  pid="$(read_pid "$backend_pid_file" || true)"

  if ! wait_for_http "${backend_url}/health" "$pid"; then
    tail -n 30 "$backend_log" >&2 || true
    kill -TERM "$pid" 2>/dev/null || true
    rm -f "$backend_pid_file"
    fail "GIS 后端启动失败"
  fi
  log "GIS 后端已启动（PID $pid）"
}

start_web() {
  local pid
  pid="$(read_pid "$web_pid_file" || true)"
  if pid_matches "$pid" "apps/geospace-web/scripts/start.mjs"; then
    log "Web 已在运行（PID $pid）"
    return 0
  fi
  rm -f "$web_pid_file"

  if http_ready "$web_url"; then
    log "检测到已运行的 Web：$web_url"
    return 0
  fi
  if port_open 127.0.0.1 "$web_port"; then
    fail "Web 端口 $web_port 已被其他进程占用"
  fi

  printf '\n[%s] 启动 Web\n' "$(date '+%Y-%m-%d %H:%M:%S')" >> "$web_log"
  launch_detached "$web_pid_file" "$web_log" node "$web_start_script"
  pid="$(read_pid "$web_pid_file" || true)"

  if ! wait_for_http "$web_url" "$pid"; then
    tail -n 30 "$web_log" >&2 || true
    kill -TERM "$pid" 2>/dev/null || true
    rm -f "$web_pid_file"
    fail "Web 启动失败"
  fi
  log "Web 已启动（PID $pid）"
}

start_all() {
  start_backend
  start_web
  printf '\n'
  log "GeoSpace 已就绪：$web_url"
  log "GIS 后端：${backend_url}/health"
  log "Earth Engine 项目：${GEOSPACE_GEE_PROJECT:-未配置}"
  if [[ -n "${GEOSPACE_GEE_SITE:-}" ]]; then
    log "Earth Engine SDK：$GEOSPACE_GEE_SITE"
  fi
  log "日志目录：$log_dir"
}

stop_one() {
  local name="$1"
  local pid_file="$2"
  local marker="$3"
  local pid
  pid="$(read_pid "$pid_file" || true)"
  if ! pid_matches "$pid" "$marker"; then
    rm -f "$pid_file"
    log "$name 未运行"
    return 0
  fi

  kill -TERM "$pid" 2>/dev/null || true
  local attempts=0
  while kill -0 "$pid" 2>/dev/null && (( attempts < 40 )); do
    attempts=$((attempts + 1))
    sleep 0.25
  done
  if kill -0 "$pid" 2>/dev/null; then
    kill -KILL "$pid" 2>/dev/null || true
  fi
  rm -f "$pid_file"
  log "$name 已停止（PID $pid）"
}

stop_all() {
  stop_one "Web" "$web_pid_file" "apps/geospace-web/scripts/start.mjs"
  stop_one "GIS 后端" "$backend_pid_file" "app.main:app"
}

status_all() {
  local backend_pid web_pid
  backend_pid="$(read_pid "$backend_pid_file" || true)"
  web_pid="$(read_pid "$web_pid_file" || true)"
  if pid_matches "$backend_pid" "app.main:app" && http_ready "${backend_url}/health"; then
    log "GIS 后端：运行中（PID $backend_pid）"
  else
    log "GIS 后端：未运行"
  fi
  if pid_matches "$web_pid" "apps/geospace-web/scripts/start.mjs" && http_ready "$web_url"; then
    log "Web：运行中（PID $web_pid，$web_url）"
  else
    log "Web：未运行"
  fi
}

open_browser() {
  if [[ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
    fail "未检测到图形桌面，无法打开浏览器"
  fi
  if command -v xdg-open >/dev/null 2>&1; then
    setsid -f xdg-open "$web_url" >/dev/null 2>&1
  elif command -v gio >/dev/null 2>&1; then
    setsid -f gio open "$web_url" >/dev/null 2>&1
  else
    fail "找不到 xdg-open 或 gio，无法打开浏览器"
  fi
}

case "${1:-start}" in
  start)
    prepare_runtime
    start_all
    ;;
  launch)
    prepare_runtime
    start_all
    open_browser
    ;;
  backend)
    prepare_runtime
    start_backend
    ;;
  desktop)
    prepare_runtime
    stop_one "Web" "$web_pid_file" "apps/geospace-web/scripts/start.mjs"
    start_backend
    ;;
  stop)
    stop_all
    ;;
  restart)
    prepare_runtime
    stop_all
    start_all
    ;;
  status)
    prepare_runtime
    status_all
    ;;
  *)
    printf '用法：%s {start|launch|backend|desktop|stop|restart|status}\n' "$0" >&2
    exit 2
    ;;
esac
