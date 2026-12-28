"""Explicit, isolated provisioning. No imports from the workbench or model server."""
import argparse
import hashlib
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlopen

REVISION = "5850ab45f587c112167512ffef949107115e26a0"
BASE = f"https://huggingface.co/Xenova/slimsam-77-uniform/resolve/{REVISION}/onnx/"
WEIGHTS = {
    "vision_encoder.onnx": (23276014, "9f8433273a6750b587779baa0cf5508111001bf7e7acfcf585d370139fd366d0"),
    "prompt_encoder_mask_decoder.onnx": (16557892, "f4514391764fbd56e08e119060d874ecd7d52994bfb1968af159e12d4943b5bb"),
}
HOME = Path(os.environ.get("GEOSPACE_SLIMSAM_HOME", Path(__file__).resolve().parent / ".deps")).expanduser().resolve()
RUNTIME = HOME / "runtime"
PACKAGES = ["onnxruntime==1.32.0", "flatbuffers==26.12.11", "protobuf==7.37.1"]


def verified(path, name):
    size, digest = WEIGHTS[name]
    return path.is_file() and path.stat().st_size == size and hashlib.sha256(path.read_bytes()).hexdigest() == digest


def prepare_weights(source=None):
    models = HOME / "models"
    models.mkdir(parents=True, exist_ok=True)
    for name, (size, _) in WEIGHTS.items():
        target = models / name
        if verified(target, name):
            continue
        print(f"准备 {name} …", flush=True)
        with tempfile.TemporaryDirectory(dir=models) as tmp:
            stage = Path(tmp) / name
            with ((source / name).open("rb") if source else urlopen(BASE + name, timeout=120)) as src:
                with stage.open("wb") as dst:
                    while chunk := src.read(1024 * 1024):
                        if dst.tell() + len(chunk) > size:
                            raise ValueError(f"{name} 文件过大")
                        dst.write(chunk)
            if not verified(stage, name):
                raise ValueError(f"{name} 校验失败，未替换已有文件")
            stage.replace(target)


def prepare_runtime(wheels=None):
    if importlib.util.find_spec("pip"):
        command = [sys.executable, "-m", "pip", "install", "--upgrade"]
    elif shutil.which("uv"):
        command = ["uv", "pip", "install", "--python", sys.executable, "--system-certs"]
    else:
        raise RuntimeError("请使用含 pip 的 GeoSpace Python 环境，或将 uv 加入 PATH")
    if wheels:
        command.extend(["--no-index", "--find-links", str(wheels)])
    subprocess.run(command + ["--target", str(RUNTIME), "--no-deps", "--only-binary", ":all:", *PACKAGES], check=True)


def main():
    parser = argparse.ArgumentParser(description="为当前 GeoSpace Python 环境准备 SlimSAM 插件资源")
    parser.add_argument("--models", type=Path, help="从已有 ONNX 文件目录导入")
    parser.add_argument("--wheels", type=Path, help="从离线 wheel 目录安装运行时")
    parser.add_argument("--check", action="store_true", help="只校验，不下载")
    parser.add_argument("--models-only", action="store_true")
    args = parser.parse_args()
    if not args.check:
        if not args.models_only:
            prepare_runtime(args.wheels)
        prepare_weights(args.models)
    for name in WEIGHTS:
        if not verified(HOME / "models" / name, name):
            raise SystemExit(f"模型缺失或校验失败 · {name}")
    if not args.models_only:
        sys.path.insert(0, str(RUNTIME))
        import onnxruntime
        if onnxruntime.__version__ != "1.32.0" or "CPUExecutionProvider" not in onnxruntime.get_available_providers():
            raise SystemExit("请检查 ONNX Runtime 版本和 CPU 支持")
    print(f"SlimSAM 资源已校验 · {HOME}")


if __name__ == "__main__":
    main()
