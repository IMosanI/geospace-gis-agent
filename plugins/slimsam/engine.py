"""One CPU session pair and one image embedding per service process."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import runpy
import sys
import threading

import numpy as np
from PIL import Image
from scipy import ndimage

setup = runpy.run_path(str(Path(__file__).with_name("setup_slimsam.py")))
REVISION = setup["REVISION"]
LOCK = threading.Lock()
_sessions = None
_cache = None


@contextmanager
def encoder_slot():
    """Serialize peak allocations across the workbench and its GIS task workers."""
    with (setup["HOME"] / ".encoder.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            if not lock.tell():
                lock.write(b"0")
                lock.flush()
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            except OSError as exc:
                raise ValueError("影像编码忙，请稍后重试") from exc
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        yield  # Closing the descriptor releases the lock, including on exceptions.


def sessions():
    global _sessions
    if _sessions is None:
        models = setup["HOME"] / "models"
        if not all(setup["verified"](models / name, name) for name in setup["WEIGHTS"]):
            raise ValueError("模型缺失或校验失败，请先运行插件中的 setup_slimsam.py")
        runtime = str(setup["RUNTIME"])
        sys.path.insert(0, runtime)
        try:
            import onnxruntime as ort
        except (ImportError, OSError) as exc:
            raise ValueError("未能加载 ONNX Runtime，请用 GeoSpace 的 Python 运行 setup_slimsam.py") from exc
        finally:
            sys.path.remove(runtime)
        if ort.__version__ != "1.32.0":
            raise ValueError("ONNX Runtime 版本不符，请检查插件环境并重启服务")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        # Global attention uses large temporary matrices. Do not retain their
        # high-water allocation in every idle API and task worker process.
        options.enable_cpu_mem_arena = False
        options.enable_mem_pattern = False
        _sessions = tuple(ort.InferenceSession(str(models / name), options, providers=["CPUExecutionProvider"])
                          for name in ("vision_encoder.onnx", "prompt_encoder_mask_decoder.onnx"))
    return _sessions


def encode(encoder, rgb, size):
    global _cache
    key = (rgb.shape, hashlib.sha256(rgb).digest())
    if _cache is not None and key == _cache[0]:
        return _cache[1]
    w, h = size
    resized = np.asarray(Image.fromarray(rgb).resize(size, Image.Resampling.BILINEAR), dtype=np.float32)
    resized /= 255
    resized -= [.485, .456, .406]
    resized /= [.229, .224, .225]
    tensor = np.zeros((1, 3, 1024, 1024), dtype=np.float32)
    tensor[0, :, :h, :w] = resized.transpose(2, 0, 1)
    with encoder_slot():
        outputs = encoder.run(None, {"pixel_values": tensor})
    _cache = key, dict(zip([node.name for node in encoder.get_outputs()], outputs))
    return _cache[1]


def components(mask, minimum, points):
    labels, count = ndimage.label(mask)
    keep = np.bincount(labels.ravel(), minlength=count + 1) >= minimum
    if points:
        touched = np.zeros(count + 1, dtype=bool)
        for x, y in points:
            touched[labels[y, x]] = True
        keep &= touched
    keep[0] = False
    return keep[labels]


def predict(rgb, valid, request):
    height, width = valid.shape
    ratio = 1024 / max(width, height)
    w, h = max(1, round(width * ratio)), max(1, round(height * ratio))
    # Pixel centres in the unpadded part of the decoder's 256 x 256 grid.
    ix = ((np.arange(width) + .5) * w / width / 4).astype(int)
    iy = ((np.arange(height) + .5) * h / height / 4).astype(int)
    points = request.positive + request.negative
    labels = [1] * len(request.positive) + [0] * len(request.negative)
    if request.box:
        points += [request.box[:2], request.box[2:]]
        labels += [2, 3]
    coords = np.asarray(points, dtype=np.float32) * np.array([w / width, h / height], dtype=np.float32)
    with LOCK:
        encoder, decoder = sessions()
        embedding = encode(encoder, rgb, (w, h))
        scores, logits = decoder.run(["iou_scores", "pred_masks"], {
            **embedding, "input_points": coords[None, None],
            "input_labels": np.array([[labels]], dtype=np.int64),
        })
    scores = scores[0, 0]
    candidates = []
    for plane in logits[0, 0]:
        selected = (plane[np.ix_(iy, ix)] > 0) & valid
        if request.box and request.clip_box:
            left, top, right, bottom = request.box
            selected[:top] = selected[bottom + 1:] = False
            selected[:, :left] = selected[:, right + 1:] = False
        candidates.append(components(selected, request.min_pixels, request.positive if request.clicked_only else []))

    def misses(mask):
        return sum(not mask[y, x] for x, y in request.positive) + sum(bool(mask[y, x]) for x, y in request.negative)

    # Rank usable candidates by prompt agreement first, then by the model estimate.
    index = request.candidate - 1 if request.candidate else min(
        range(3), key=lambda i: (not candidates[i].any(), misses(candidates[i]), -scores[i]))
    mask = candidates[index]
    pixels = int(mask.sum())
    if not pixels:
        raise ValueError("没有保留下来的区域，请切换候选、降低最小像素数或调整提示")
    warnings = []
    if misses(mask):
        warnings.append("部分提示未满足，请补点或切换候选")
    if pixels > .7 * valid.sum():
        warnings.append("结果覆盖超过七成有效区域，请检查背景")
    return mask, {
        "candidate": index + 1, "scores": [round(float(s), 4) for s in scores],
        "selected_pixels": pixels, "valid_pixels": int(valid.sum()), "warnings": warnings,
    }
