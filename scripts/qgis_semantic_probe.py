"""Synthetic two-engine buffer probe. Not a formal thesis experiment."""
import argparse
import json
from pathlib import Path
import time
from uuid import uuid4
from urllib.parse import urlsplit
import httpx
from pyproj import Transformer
from shapely.geometry import shape
from shapely.ops import transform


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8768")
    parser.add_argument("--output", default=".state/c1-api-evidence/qgis-semantic-probe.json")
    args = parser.parse_args()
    origin = urlsplit(args.api)
    if origin.hostname not in ("127.0.0.1", "localhost", "::1") or origin.username or origin.password:
        parser.error("probe API must be local and contain no credentials")
    collection = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "id": "synthetic-school-" + str(i), "properties": {"name": "synthetic school " + str(i)},
         "geometry": {"type": "Point", "coordinates": [lon, 30.67]}}
        for i, lon in enumerate([104.07, 104.08], 1)]}
    with httpx.Client(base_url=args.api, timeout=40) as api:
        def request(method, path, body=None):
            response = api.request(method, path, json=body) if body is not None else api.request(method, path)
            response.raise_for_status(); return response.json()
        catalog = request("GET", "/v1/providers/qgis/algorithms")
        project = request("POST", "/v1/projects", {"name": "Synthetic QGIS semantic probe"})
        dataset = request("POST", "/v1/datasets", {"name": "Synthetic schools", "geojson": collection})
        root = "/v1/projects/" + project["id"]
        request("POST", root + "/layers", {"name": dataset["name"], "resource": {"kind": "dataset", "id": dataset["id"], "version": dataset["version"]}})
        proofs, outputs = [], {}
        for engine, dissolve in [("qgis", False), ("qgis", True), ("python", True)]:
            task = request("POST", root + "/tasks", {"request_key": str(uuid4()), "tool_id": "vector.buffer", "implementation_id": engine,
                "input": {"source": {"kind": "dataset", "id": dataset["id"]}, "distance": 1, "unit": "km", "dissolve": dissolve}, "output_name": engine + " synthetic 1km " + str(dissolve)})
            end = time.monotonic() + 150
            while task["status"] in ("queued", "running", "cancelling") and time.monotonic() < end:
                time.sleep(.2); task = request("GET", root + "/tasks/" + task["id"])
            if task["status"] != "succeeded": raise RuntimeError("GIS task did not succeed: " + str(task.get("error")))
            artifact = request("GET", "/v1/artifacts/" + task["artifact_id"])
            assert len(artifact["features"]) == (1 if dissolve else 2)
            assert artifact["metadata"]["distance_m"] == 1000 and artifact["metadata"]["implementation_id"] == engine
            outputs[(engine, dissolve)] = artifact
            proofs.append({"task_id": task["id"], "implementation": engine, "dissolve": dissolve, "feature_count": len(artifact["features"]), "distance_m": 1000,
                "output_layer": task["output_layer_id"], "engine_version": artifact["metadata"].get("engine_version"), "events": request("GET", root + "/tasks/" + task["id"] + "/events")})
        forward = Transformer.from_crs("EPSG:4326", "EPSG:32648", always_xy=True)
        qgis = transform(forward.transform, shape(outputs[("qgis", True)]["features"][0]["geometry"]))
        python = transform(forward.transform, shape(outputs[("python", True)]["features"][0]["geometry"]))
        comparison = {"relative_area_error": abs(qgis.area - python.area) / python.area, "hausdorff_m": qgis.hausdorff_distance(python)}
        assert comparison["relative_area_error"] < 1e-5 and comparison["hausdorff_m"] < .1
        proof = {"synthetic_data": True, "project_id": project["id"], "qgis_version": catalog["version"], "catalog_count": catalog["count"], "catalog_is_execution_proof": False, "tasks": proofs, "comparison": comparison}
        destination = Path(args.output); destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"tasks_succeeded": len(proofs), "comparison": comparison}))


if __name__ == "__main__":
    main()
