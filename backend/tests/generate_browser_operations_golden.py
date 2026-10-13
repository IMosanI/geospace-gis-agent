"""Regenerate deterministic Python geometry truth for browser engine parity.

Run from repository root: PYTHONPATH=backend .venv/bin/python backend/tests/generate_browser_operations_golden.py
"""
import json
from pathlib import Path

from app.builtin_modules.vector_operations import calculate


def feature(kind, coordinates, identifier="poly"):
    return {"type": "Feature", "id": identifier, "geometry": {"type": kind, "coordinates": coordinates},
            "properties": {"text": "孔洞", "number": 2.5, "bool": True, "null": None,
                           "nested": {"array": [1, False, None, {"value": "x"}]}}}


def fc(*features):
    return {"type": "FeatureCollection", "features": list(features)}


def ring(x1, y1, x2, y2):
    return [[x1, y1], [x2, y1], [x2, y2], [x1, y2], [x1, y1]]


def generate():
    hole_polygon = [ring(0, 0, 8, 8), ring(2, 2, 4, 4)]
    multipart = fc(feature("MultiPolygon", [hole_polygon, [ring(10, 0, 12, 2)]], 700))
    point_line = fc(feature("MultiPoint", [[0, 0], [3, 1], [1, 4]], "points"),
                    feature("MultiLineString", [[[1, 1], [3, 2]], [[4, 4], [5, 6]]], "lines"),
                    feature("LineString", [[-1, 0], [1, 2]], 9),
                    feature("Point", [6, 2], "point"))
    polygons = fc(feature("Polygon", hole_polygon), feature("Polygon", [ring(6, 0, 10, 6)], "overlap"))
    global_points = fc(feature("MultiPoint", [[0, 0], [4, 0], [1, 3]], "triangle"),
                       feature("Point", [5, 2], "far"))
    cases = []

    def add(name, operation, source, mask=None):
        case = {"name": name, "tool_id": "vector." + operation, "source": source,
                "expected": calculate(operation, source, mask)}
        if mask is not None:
            case["mask"] = mask
        cases.append(case)

    for operation in ("centroid", "convex_hull", "envelope", "explode", "dissolve", "difference"):
        add(operation + "_empty", operation, fc(), fc() if operation == "difference" else None)
    for operation in ("centroid", "explode"):
        add(operation + "_holes_multipart", operation, multipart)
        add(operation + "_points_lines", operation, point_line)
    for operation in ("convex_hull", "envelope"):
        add(operation + "_global_points", operation, global_points)
        add(operation + "_holes_multipart", operation, multipart)
    add("dissolve_holes_multipart", "dissolve", multipart)
    add("dissolve_overlapping_polygons", "dissolve", polygons)
    add("difference_overlapping_masks", "difference", multipart,
        fc(feature("Polygon", [ring(5, -1, 9, 3)], "mask-a"), feature("Polygon", [ring(6, 1, 11, 5)], "mask-b")))
    add("difference_cover_all", "difference", multipart, fc(feature("Polygon", [ring(-1, -1, 13, 9)])))
    add("difference_empty_mask", "difference", multipart, fc())
    add("difference_hole_mask", "difference", fc(feature("Polygon", [ring(0, 0, 8, 8)])),
        fc(feature("Polygon", [ring(1, 1, 7, 7), ring(3, 3, 5, 5)])))
    add("difference_creates_hole", "difference", fc(feature("Polygon", [ring(0, 0, 8, 8)])),
        fc(feature("Polygon", [ring(1, 1, 2, 2)])))
    return {"schema_version": "1.0.0", "cases": cases}


if __name__ == "__main__":
    target = Path(__file__).resolve().parents[2] / "plugins/dsh-geospace/tests/fixtures/browser-operations-golden.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(generate(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Generated {len(generate()['cases'])} cases: {target}")
