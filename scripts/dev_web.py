#!/usr/bin/env python3
"""Run the independent Web and GIS service from a source checkout, loopback only."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
CORE = ROOT / "packages/gis-core"
WEB = ROOT / "apps/geospace-web"


def version_major(executable: str) -> int:
    value = subprocess.check_output([executable, "--version"], text=True).strip()
    return int(value.lstrip("v").split(".")[0])


def run(args: list[str | Path], *, env: dict[str, str] | None = None) -> None:
    subprocess.run([str(arg) for arg in args], cwd=ROOT, env=env, check=True)


def npm_path() -> str:
    path = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not path:
        raise RuntimeError("没有找到 npm，请先安装 Node.js 24 或更新版本。")
    return path


def setup(npm: str, registry: str | None) -> None:
    env = os.environ.copy()
    if registry:
        env["npm_config_registry"] = registry
    # package-lock resolved URLs are canonical npm URLs; npm's default registry replacement
    # honors the configured registry while retaining the exact integrity and version.
    run([npm, "ci", "--prefix", CORE], env=env)
    run([npm, "ci", "--prefix", WEB], env=env)
    run([npm, "run", "build", "--prefix", WEB], env=env)
    if not PYTHON.is_file():
        run([sys.executable, "-m", "venv", VENV])
    run([PYTHON, "-m", "pip", "install", "-r", ROOT / "backend/requirements-dev.txt"])


def port_number(value: str) -> int:
    port = int(value)
    if not 1024 <= port <= 65535:
        raise argparse.ArgumentTypeError("请输入 1024–65535 的端口")
    return port


def require_free_port(port: int) -> None:
    # Check only loopback; never terminate unrelated processes.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError as error:
            raise RuntimeError(f"端口 {port} 无法监听，请选择其他端口。") from error


def wait_json(process: subprocess.Popen, url: str, timeout: float = 90,
              headers: dict[str, str] | None = None) -> dict:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"服务提前退出（退出码 {process.returncode}）：{url}")
        try:
            with opener.open(urllib.request.Request(url, headers=headers or {}), timeout=8) as response:
                payload = json.load(response)
            if isinstance(payload, dict):
                return payload
        except (OSError, ValueError, urllib.error.URLError) as error:
            last_error = error
        time.sleep(0.5)
    raise RuntimeError(f"服务启动超时：{url} ({last_error})")


def stop(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--setup", action="store_true", help="锁定依赖安装、构建前端，再启动")
    parser.add_argument("--setup-only", action="store_true", help="只安装依赖与构建，不启动")
    parser.add_argument("--registry", help="仅安装阶段选用的 npm registry，例如 https://registry.npmmirror.com")
    parser.add_argument("--check", action="store_true", help="启动并检查前后端，完成后立即停止")
    parser.add_argument("--web-port", type=port_number, default=18780)
    parser.add_argument("--gis-port", type=port_number, default=8768)
    parser.add_argument("--data-dir", type=Path, default=ROOT / ".state/dev-web",
                        help="独立 Web 开发数据目录（默认 .state/dev-web）")
    args = parser.parse_args()
    if args.web_port == args.gis_port:
        parser.error("Web 与 GIS 端口必须不同。")
    if args.registry and not (args.setup or args.setup_only):
        parser.error("--registry 仅用于 --setup 或 --setup-only")
    if args.setup_only and args.check:
        parser.error("--setup-only 不启动服务，不能和 --check 同用")
    node = shutil.which("node")
    if sys.version_info < (3, 12):
        raise RuntimeError("请使用 Python 3.12 或更新版本。")
    if not node or version_major(node) < 24:
        raise RuntimeError("请先安装 Node.js 24 或更新版本。")
    if args.setup or args.setup_only:
        setup(npm_path(), args.registry)
    if args.setup_only:
        print("GeoSpace 构建完成。")
        return 0
    if not (PYTHON.is_file() and (WEB / "dist/public/index.html").is_file()
            and (WEB / "node_modules/@deepseek-ai/dsh-agent/package.json").is_file()):
        raise RuntimeError("依赖或构建产物不完整，请先带 --setup 运行。")
    require_free_port(args.gis_port)
    require_free_port(args.web_port)
    data = args.data_dir.resolve()
    data.mkdir(parents=True, exist_ok=True)
    backend_url = f"http://127.0.0.1:{args.gis_port}"
    web_url = f"http://127.0.0.1:{args.web_port}"
    env = os.environ.copy()
    env.update(
        PYTHONPATH=str(ROOT / "backend"),
        GEOSPACE_STATE_DIR=str(data / "gis"),
        GEOSPACE_HOME=str(data / "web"),
        MPLCONFIGDIR=str(data / "matplotlib"),
        GEOSPACE_BACKEND_URL=backend_url,
        GEOSPACE_HOST="127.0.0.1",
        GEOSPACE_PORT=str(args.web_port),
    )
    backend = web = None

    def interrupt(_signum, _frame):
        raise KeyboardInterrupt

    # Explicit SIGTERM handling also cleans up both children when launched by
    # a process supervisor. Ctrl+C is the normal interactive stop path.
    previous = {sig: signal.signal(sig, interrupt) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        backend = subprocess.Popen(
            [str(PYTHON), "-m", "uvicorn", "app.main:app",
             "--host", "127.0.0.1", "--port", str(args.gis_port)], cwd=ROOT, env=env,
        )
        if wait_json(backend, backend_url + "/health").get("status") != "ok":
            raise RuntimeError("GIS 服务健康检查失败")
        tools = wait_json(backend, backend_url + "/v1/tools").get("tools")
        if not isinstance(tools, list) or not tools:
            raise RuntimeError("GIS 工具目录未加载")
        web = subprocess.Popen([node, str(WEB / "scripts/start.mjs")], cwd=ROOT, env=env)
        manifest = wait_json(web, web_url + "/manifest.webmanifest")
        if manifest.get("short_name") != "GeoSpace":
            raise RuntimeError("Web 工作台构建产物检查失败")
        # The static page alone can work when the GIS gateway is broken.
        # Probe the same status endpoint used by the real workbench.
        token = env.get("GEOSPACE_ACCESS_TOKEN", "").strip()
        headers = {"Authorization": "Bearer " + token} if token else {}
        gateway = wait_json(web, web_url + "/api/geospace/status", headers=headers)
        if gateway.get("state") != "ready":
            raise RuntimeError("Web 与 GIS 服务未就绪：" + str(gateway.get("message", gateway.get("state"))))
        print(f"GeoSpace 已启动：{web_url}/\n移动工作台：{web_url}/?view=mobile"
              f"\nGIS 工具数：{len(tools)}，数据目录：{data}", flush=True)
        if args.check:
            print("前后端启动检查通过；正在停止本次检查启动的服务。")
            return 0
        print("仅监听本机；按 Ctrl+C 停止 Web 和 GIS 服务。", flush=True)
        while backend.poll() is None and web.poll() is None:
            time.sleep(0.5)
        raise RuntimeError(f"服务提前退出：GIS={backend.poll()}, Web={web.poll()}")
    except KeyboardInterrupt:
        print("\n正在停止 GeoSpace。")
        return 0
    finally:
        try:
            stop(web)
        finally:
            stop(backend)
            for sig, handler in previous.items():
                signal.signal(sig, handler)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, subprocess.CalledProcessError, ValueError) as error:
        print(f"GeoSpace 启动失败：{error}", file=sys.stderr)
        sys.exit(1)
