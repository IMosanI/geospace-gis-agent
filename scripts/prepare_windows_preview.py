#!/usr/bin/env python3
"""Build a matched, checksum-verified Windows x64 source-preview pair, without publishing."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PLATFORM = "win32-x64"


def run(args, env=None):
    subprocess.run([str(x) for x in args], cwd=ROOT, env=env, check=True)


def json_zip(z, name):
    return json.loads(z.read(name))


def verify_zip(z, required):
    names = set(z.namelist())
    if not set(required) <= names:
        raise ValueError("Missing archive files: " + ", ".join(sorted(set(required) - names)))
    if len(names) != len(z.namelist()):
        raise ValueError("Duplicate ZIP entries")
    for name in names:
        part = PurePosixPath(name)
        if part.is_absolute() or ".." in part.parts or "\\" in name or ":" in name:
            raise ValueError("Unsafe ZIP entry: " + name)
    broken = z.testzip()
    if broken:
        raise ValueError("Corrupt ZIP entry: " + broken)


def file_record(path, kind, version, platform=None):
    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    return {"kind": kind, "filename": path.name, "version": version,
            "platform": platform, "bytes": path.stat().st_size, "sha256": digest}


def verify_pair(web, runtime, source_commit):
    web = Path(web)
    runtime = Path(runtime)
    prefix = "geospace/"
    runtime_prefix = f"runtimes/{PLATFORM}/"
    with zipfile.ZipFile(web) as z:
        verify_zip(z, [prefix + p for p in ("package.json", "package-lock.json", "start.cmd",
                   "dist/server.mjs", "dist/public/index.html", "scripts/start.mjs")])
        web_version = json_zip(z, prefix + "package.json")["version"]
    with zipfile.ZipFile(runtime) as z:
        verify_zip(z, [runtime_prefix + p for p in ("manifest.json", "distributions.json",
                   "python/python.exe", "python/python314._pth", "backend/app/service_contract.py")])
        manifest = json_zip(z, runtime_prefix + "manifest.json")
        if manifest.get("platform") != PLATFORM or manifest.get("development") or manifest.get("format") != 1:
            raise ValueError("Windows production runtime manifest mismatch")
        if manifest.get("python") != "python/python.exe" or manifest.get("backend") != "backend":
            raise ValueError("Unexpected Windows runtime paths")
        version_file = z.read(runtime_prefix + "backend/app/service_contract.py").decode()
        import re
        service = re.search(r"SERVICE_VERSION\s*=\s*['\"]([^'\"]+)['\"]", version_file).group(1)
    if web.name != f"geospace-web-{web_version}.zip" or runtime.name != f"geospace-gis-{service}-{PLATFORM}.zip":
        raise ValueError("Archive file name/version mismatch")
    return {
        "schema": 1, "source_commit": source_commit, "status": "source-preview",
        "platform": PLATFORM, "node_minimum": 24, "first_start_requires_network": True,
        "windows_native_verified": False,
        "files": [file_record(web, "web", web_version), file_record(runtime, "gis-runtime", service, PLATFORM)],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--runtime-cache", type=Path, default=ROOT / ".state/windows-preview-cache")
    parser.add_argument("--npm-cache", type=Path)
    parser.add_argument("--registry", help="npm registry override, if needed")
    parser.add_argument("--skip-deps", action="store_true",
                        help="Reuse already installed dependencies and existing npm cache; always rebuild the Web")
    args = parser.parse_args()
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if subprocess.run(["git", "diff", "--quiet", "HEAD", "--"], cwd=ROOT).returncode:
        raise SystemExit("请先提交将要打包的源码；预览包必须可追溯至 Git 提交。")
    tracked = set(subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
                  .decode("utf-8").split("\0"))
    # Runtime builder copies these complete trees. Refuse even ignored local
    # files (e.g. a stray .env), instead of accidentally including them.
    for directory in (ROOT / "backend/app", ROOT / "examples"):
        for file in directory.rglob("*"):
            if file.is_symlink():
                raise SystemExit("运行包输入含符号链接，请使用干净的源码工作区：" + str(file.relative_to(ROOT)))
            if not file.is_file() or "__pycache__" in file.parts or file.suffix == ".pyc":
                continue
            if file.relative_to(ROOT).as_posix() not in tracked:
                raise SystemExit("运行包输入含未提交文件或符号链接，请使用干净的源码工作区：" + str(file.relative_to(ROOT)))
    out = (args.output or ROOT / "releases" / ("windows-preview-" + sha[:12])).resolve()
    if out.exists() and any(out.iterdir()):
        raise SystemExit("输出目录非空，请使用一个新的目录；不会覆盖旧交付。")
    out.mkdir(parents=True, exist_ok=True)
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    node = shutil.which("node")
    if not npm or not node or int(subprocess.check_output([node, "--version"], text=True).strip().lstrip("v").split(".")[0]) < 24:
        raise SystemExit("需要 Node.js 24+ 和 npm。")
    env = os.environ.copy()
    if args.npm_cache:
        env["npm_config_cache"] = str(args.npm_cache.resolve())
    if args.registry:
        env["npm_config_registry"] = args.registry
    if not args.skip_deps:
        run([npm, "ci", "--prefix", "packages/gis-core"], env)
        run([npm, "ci", "--prefix", "apps/geospace-web"], env)
    run([npm, "run", "build", "--prefix", "apps/geospace-web"], env)
    # Relocated app verifies production dependencies, service gateway, and WASM,
    # not the native Windows interpreter. The status below remains unverified.
    run([node, ROOT / "apps/geospace-web/scripts/verify-release.mjs"], env)
    run([sys.executable, ROOT / "plugins/dsh-geospace/scripts/build-runtime.py",
         "--platform", PLATFORM, "--cache", args.runtime_cache.resolve()])
    run([sys.executable, ROOT / "apps/geospace-web/scripts/pack.py", "--output", out])
    run([sys.executable, ROOT / "scripts/pack_gis_runtime.py", PLATFORM, "--output", out])
    web = next(out.glob("geospace-web-*.zip"))
    runtime = next(out.glob("geospace-gis-*-win32-x64.zip"))
    receipt = verify_pair(web, runtime, sha)
    (out / "windows-preview.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf8")
    shutil.copyfile(ROOT / "scripts/verify_windows_preview.ps1", out / "verify_windows_preview.ps1")
    print("已构建并核对匹配双包，尚未在 Windows 真机执行：", out)
    print(json.dumps(receipt, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
