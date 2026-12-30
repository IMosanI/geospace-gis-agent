"""Installed QGIS Processing catalog and a metric buffer implementation.

All algorithm arguments are fixed or validated; resource paths travel via JSON
stdin, never shell interpolation. Windows/WSL is an explicit local bridge.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time

from ..registry import ToolError

_cache = {}
_help_cache = {}
_lock = threading.Lock()


def executable(store=None):
    from .qgis_environment import selected_path
    return selected_path(store)


def is_windows_bridge(path):
    return os.name != "nt" and path.suffix.lower() in (".bat", ".exe") and str(path).startswith("/mnt/")


def external_path(path, bridge):
    if not bridge:
        return str(path)
    # No shell; source and scratch files stay on ext4 via the WSL UNC share.
    result = subprocess.run(["wslpath", "-w", str(path.resolve())], capture_output=True, text=True, timeout=5)
    if result.returncode or not result.stdout.strip():
        raise ToolError("WSL GIS resource path is unavailable", 503)
    return result.stdout.strip()


def invoke(action, algorithm_id=None, inputs=None, timeout=30, _path=None):
    path = _path or executable()
    if path is None:
        raise ToolError("QGIS Processing is not installed or configured", 503)
    if action not in ("list", "help", "run") or (action == "list" and algorithm_id is not None) or (inputs is not None and action != "run") or (action != "list" and not re.fullmatch(r"[a-z0-9][a-z0-9_]*:[a-z][a-z0-9_]*", algorithm_id or "")):
        raise ToolError("invalid QGIS operation")
    arguments = ["--json", "--skip-loading-plugins", action]
    if algorithm_id:
        arguments.append(algorithm_id)
    if inputs is not None:
        arguments.append("-")
    bridge = is_windows_bridge(path)
    if bridge:
        winpath = external_path(path, True)
        if any(c in winpath for c in '&|<>^%!"') :
            raise ToolError("unsupported QGIS executable path", 503)
        command = ('\"'+winpath+'\"' if any(c.isspace() for c in winpath) else winpath) + ' ' + ' '.join(arguments)
        argv = ["/mnt/c/Windows/System32/cmd.exe", "/d", "/c", command]
    elif os.name == "nt" and path.suffix.lower() == ".bat":
        argv = [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", str(path), *arguments]
    else:
        argv = [str(path), *arguments]
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    try:
        # list/help must not inherit the managed service's open control pipe.
        process = subprocess.run(argv, input=json.dumps({"inputs": inputs}, ensure_ascii=False) if inputs is not None else "",
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env, cwd="/mnt/c/Windows" if bridge else None)
    except subprocess.TimeoutExpired as error:
        raise ToolError("QGIS Processing exceeded execution timeout", 504) from error
    except OSError as error:
        raise ToolError("QGIS Processing could not start", 503) from error
    if process.returncode:
        # Vendor stdout/stderr may contain paths/credentials. Do not publish it.
        raise ToolError("QGIS Processing failed; inspect local worker diagnostics", 422)
    try:
        # QGIS 4.4 may concatenate a separate log_history document to
        # --json output. Discard only that exact trailer, never arbitrary
        # trailing output, diagnostic text or a second processing result.
        payload = process.stdout.strip()
        result, end = json.JSONDecoder().raw_decode(payload)
        trailing = payload[end:].strip()
        if trailing:
            history = json.loads(trailing)
            if not (isinstance(history, dict) and set(history) == {'log_history'}
                    and isinstance(history['log_history'], list)):
                raise ValueError('unexpected QGIS output')
    except (ValueError, RecursionError) as error:
        raise ToolError("QGIS returned an invalid JSON response", 502) from error
    if not isinstance(result, dict):
        raise ToolError("QGIS returned an invalid response", 502)
    return result


def catalog(*, refresh=False):
    path = executable()
    if path is None:
        raise ToolError("QGIS Processing is unavailable", 503)
    key = str(path)
    with _lock:
        cached = _cache.get(key)
        if not refresh and cached and time.monotonic() - cached[0] < 300:
            return cached[1]
        raw = invoke("list")
        _help_cache.clear()
        algorithms = []
        for provider_id, provider in raw.get("providers", {}).items():
            for identifier, metadata in provider.get("algorithms", {}).items():
                algorithms.append({"id": identifier, "provider": provider_id, **metadata,
                    "execution_status": "catalog_only"})
        result = {"provider_id": "qgis", "version": raw.get("qgis_version"), "plugins_loaded": False,
                  "algorithms": algorithms, "count": len(algorithms), "validated_implementations": ["vector.buffer:qgis"]}
        _cache[key] = (time.monotonic(), result)
        return result


def algorithm_help(identifier):
    if not any(a["id"] == identifier for a in catalog()["algorithms"]):
        raise ToolError("QGIS algorithm not in installed catalog", 404)
    key = (str(executable()), identifier)
    with _lock:
        if key not in _help_cache:
            _help_cache[key] = invoke("help", identifier)
        return _help_cache[key]


def metric_buffer(data, store):
    from copy import deepcopy
    from pyproj import CRS, Transformer
    from shapely.geometry import mapping, shape
    from ..coordinates import transform
    from ..geometry import checked_collection, regional_crs, _coordinates
    from ..registry import resolve_source

    if data.source is None:
        raise ToolError("QGIS metric buffer currently requires a source layer")
    _, collection, provenance = resolve_source(store, data.source)
    distance_m = data.distance * (1000 if data.unit == "km" else 1)
    crs = regional_crs(collection, distance_m)
    metadata = {"distance_m": distance_m, "distance": data.distance, "unit": data.unit, "dissolve": data.dissolve,
                "source_crs": "EPSG:4326", "output_crs": "EPSG:4326", "source_count": len(collection["features"]),
                "calculation_crs": crs.to_string() if crs else None, "implementation_id": "qgis", "algorithm_id": "native:buffer"}
    output = {"type": "FeatureCollection", "features": [], "metadata": metadata}
    if crs is None:
        metadata["empty_input"] = True
        return output, [provenance]
    path = executable()
    if path is None:
        raise ToolError("QGIS Processing is unavailable", 503)
    forward = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    backward = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    projected = []
    for index, feature in enumerate(collection["features"]):
        geometry = transform(forward.transform, shape(feature["geometry"]))
        if geometry.is_empty or not geometry.is_valid:
            raise ToolError("source geometry is invalid after metric projection")
        projected.append({"type": "Feature", "geometry": mapping(geometry), "properties": {"gs_source_index": index}})
    # No user-selected destination, script path or URI enters the executor.
    with tempfile.TemporaryDirectory(prefix="geospace-qgis-") as scratch:
        root = Path(scratch)
        source, destination = root / "input.geojson", root / "buffer.geojson"
        source.write_text(json.dumps({"type": "FeatureCollection", "crs": {"type": "name", "properties": {"name": crs.to_string()}}, "features": projected}), encoding="utf-8")
        bridge = is_windows_bridge(path)
        result = invoke("run", "native:buffer", {"INPUT": external_path(source, bridge), "DISTANCE": distance_m, "SEGMENTS": 32,
            "END_CAP_STYLE": 0, "JOIN_STYLE": 0, "MITER_LIMIT": 2, "DISSOLVE": data.dissolve, "SEPARATE_DISJOINT": False,
            "OUTPUT": external_path(destination, bridge)}, timeout=120)
        if not destination.is_file() or destination.stat().st_size > 16 * 1024 * 1024:
            raise ToolError("QGIS did not produce a bounded vector result", 502)
        raw = json.loads(destination.read_text(encoding="utf-8"))
        if CRS.from_user_input(raw.get("crs", {}).get("properties", {}).get("name", "EPSG:4326")) != crs:
            raise ToolError("QGIS output CRS does not match metric calculation CRS", 502)
        features = raw.get("features", [])
        if raw.get("type") != "FeatureCollection" or not features or (data.dissolve and len(features) != 1) or (not data.dissolve and len(features) != len(projected)):
            raise ToolError("QGIS buffer output violates cardinality contract", 502)
        seen = set()
        for feature in features:
            metric = shape(feature["geometry"])
            if metric.is_empty or not metric.is_valid or metric.geom_type not in ("Polygon", "MultiPolygon"):
                raise ToolError("QGIS buffer output is not a valid polygon", 502)
            geometry = transform(backward.transform, metric)
            if geometry.is_empty or not geometry.is_valid or geometry.bounds[2] - geometry.bounds[0] > 180:
                raise ToolError("buffer result is invalid after WGS84 reprojection")
            if any(not (-180 < c[0] < 180 and -90 < c[1] < 90) for c in _coordinates(mapping(geometry)["coordinates"])):
                raise ToolError("buffer crosses the antimeridian or reaches a pole")
            if data.dissolve:
                item = {"type": "Feature", "properties": None, "provenance": {"source_indices": list(range(len(projected)))}}
            else:
                index = feature.get("properties", {}).get("gs_source_index")
                if type(index) is not int or not 0 <= index < len(projected) or index in seen:
                    raise ToolError("QGIS output source lineage is invalid", 502)
                seen.add(index)
                item = deepcopy(collection["features"][index]); item.pop("bbox", None)
                item["provenance"] = {"source_index": index, "source_id": item.get("id")}
            item["geometry"] = mapping(geometry); output["features"].append(item)
        if not data.dissolve:
            output["features"].sort(key=lambda f: f["provenance"]["source_index"])
        metadata["engine_version"] = result.get("qgis_version")
    return checked_collection(output), [provenance]
