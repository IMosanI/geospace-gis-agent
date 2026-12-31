"""Bounded project-scoped presentation records, not an agent-generated UI program.

Read only task receipts and approved scalar artifact metadata in a single DB
snapshot. Never expose task prompts/inputs, feature attributes/geometries,
credentials, logs, filesystem paths, or arbitrary artifact URLs.
"""
import sqlite3

from .json_values import finite_web_number
from .registry import ToolError

LIMIT = 40
PREVIEW_LIMIT = 8 * 1024 * 1024
ASSET_LIMIT = 20 * 1024 * 1024
MEDIA = {"png": "image/png", "pdf": "application/pdf", "svg": "image/svg+xml", "jpg": "image/jpeg", "tiff": "image/tiff"}

TASK_FIELDS = """
    id, status, json_extract(record,'$.request.tool_id') AS tool_id,
    substr(json_extract(record,'$.request.output_name'),1,200) AS name,
    json_extract(record,'$.updated_at') AS updated_at,
    json_extract(record,'$.artifact_id') AS artifact_id,
    json_extract(record,'$.output_resource.version') AS output_version,
    json_extract(record,'$.output_layer_id') AS output_layer_id,
    coalesce(json_extract(record,'$.publish_layer'),1) AS publish_layer
"""
TASK_SCOPE = "project_id=? AND json_extract(record,'$.model_run_id') IS NULL"

# A fixed metadata projection. SQLite returns only these scalar values; e.g.
# FeatureCollection properties and coordinates never enter the response.
NUMBER_FIELDS = {
    "feature_count": "$.feature_count",
    "dataset_count": "$.dataset.feature_count",
    "summary_count": "$.summary.feature_count",
    "raster_width": "$.raster.width",
    "raster_height": "$.raster.height",
    "raster_bands": "$.raster.count",
    "valid_count": "$.metadata.valid_count",
    "selected_count": "$.metadata.selected_count",
    "selected_area_km2": "$.metadata.selected_area_km2",
    "area_km2": "$.metadata.area_km2",
    "otsu_threshold": "$.metadata.otsu_threshold",
    "display_pixels": "$.metadata.display.valid_pixels",
    "dpi": "$.metadata.canvas.dpi",
    "returned_rows": "$.returned_rows",
}


def _number_expr(path, label):
    return f"CASE WHEN json_type(body,'{path}') IN ('integer','real') THEN json_extract(body,'{path}') END AS {label}"


def _array_expr(path, label):
    return f"CASE WHEN json_type(body,'{path}')='array' THEN json_array_length(body,'{path}') END AS {label}"


ARTIFACT_FIELDS = ", ".join([
    "substr(json_extract(body,'$.metadata.area_label'),1,48) AS area_label",
    "substr(json_extract(body,'$.type'),1,64) AS type",
    "substr(json_extract(body,'$.format'),1,8) AS format",
    "substr(json_extract(body,'$.projection'),1,120) AS projection",
    "substr(json_extract(body,'$.raster.crs'),1,120) AS raster_crs",
    *[_number_expr(path, label) for label, path in NUMBER_FIELDS.items()],
    _array_expr("$.features", "features"),
    _array_expr("$.rows", "rows"),
    _array_expr("$.metadata.report.rows", "report_rows"),
    _array_expr("$.metadata.layout_qa", "qa_count"),
])


def _metric(values, label, value, unit=None):
    if isinstance(value, (float, int)) and not isinstance(value, bool) and finite_web_number(value):
        values.append({"label": label, "value": value, **({"unit": unit} if unit else {})})
    elif isinstance(value, str) and value and len(value) <= 120 and all(ord(c) >= 32 for c in value):
        values.append({"label": label, "value": value, **({"unit": unit} if unit else {})})


def _artifact_details(connection, artifact_id):
    return connection.execute(f"SELECT {ARTIFACT_FIELDS} FROM artifacts WHERE id=?", (artifact_id,)).fetchone()


def _map_assets(connection, artifact_id, fmt):
    # Legacy map.compose used SVG without a top-level format.
    if fmt not in MEDIA:
        fmt = "svg" if fmt is None else None
    assets = {row[0]: (row[1], row[2]) for row in connection.execute(
        "SELECT name,media_type,length(blob) FROM artifact_assets WHERE artifact_id=? AND name IN ('map.png','map.svg','map.pdf','map.jpg','map.tiff')", (artifact_id,)
    )}
    preview = assets.get("map.png")
    primary = assets.get("map." + fmt) if fmt else None
    return (
        fmt if primary and primary[0] == MEDIA[fmt] and 0 < primary[1] <= ASSET_LIMIT else None,
        bool(preview and preview[0] == MEDIA["png"] and 0 < preview[1] <= PREVIEW_LIMIT),
    )


def _record(connection, project, row):
    task_id, tool_id = row["id"], row["tool_id"]
    result = {
        "task_id": task_id, "tool_id": tool_id, "name": row["name"] or tool_id,
        "status": row["status"], "updated_at": row["updated_at"],
        "kind": "task", "artifact_id": None, "output_layer_id": None,
        "resource": None, "metrics": [], "preview_path": None,
        "download_path": None, "format": None,
    }
    if row["status"] != "succeeded" or not row["artifact_id"]:
        return result
    artifact_id = row["artifact_id"]
    item = _artifact_details(connection, artifact_id)
    if item is None:
        return result
    item = dict(item)
    result["artifact_id"] = artifact_id
    if row["output_version"]:
        result["output_resource"]=dict(kind="artifact",id=artifact_id,version=row["output_version"])
    kind = result["kind"] = {
        "Feature": "vector", "FeatureCollection": "vector",
        "RasterResult": "raster", "MapLayout": "map", "DatasetSummary": "report",
        "AnalysisReport": "report",
    }.get(item["type"], "document")
    metrics = result["metrics"]
    if kind == "vector":
        _metric(metrics, "要素数", 1 if item["type"] == "Feature" else item["features"])
    elif kind == "raster":
        # Report actual analysis statistics first, not presentation counts.
        _metric(metrics, "有效像元", item["valid_count"], "px")
        _metric(metrics, "目标像元", item["selected_count"], "px")
        a = item["selected_area_km2"] if item["selected_area_km2"] is not None else item["area_km2"]
        title = "目标区面积" if item["selected_area_km2"] is not None or tool_id=="raster.otsu" else "统计面积"
        _metric(metrics, title + (" · " + item["area_label"] if item["area_label"] else ""), a, "km²")
        _metric(metrics, "Otsu 阈值", item["otsu_threshold"])
        if item["raster_width"] and item["raster_height"]:
            _metric(metrics, "栅格尺寸", f'{item["raster_width"]} × {item["raster_height"]}', "px")
        _metric(metrics, "波段数", item["raster_bands"])
        _metric(metrics, "坐标系", item["raster_crs"])
    elif kind == "map":
        base = f"/v1/projects/{project.id}/assistant-results/{task_id}"
        fmt, preview = _map_assets(connection, artifact_id, item["format"])
        result["format"] = fmt
        if preview:
            result["preview_path"] = base + "/preview.png"
        if fmt:
            result["download_path"] = base + "/asset/" + fmt
        _metric(metrics, "格式", fmt.upper() if fmt else None)
        _metric(metrics, "分辨率", item["dpi"], "DPI")
        _metric(metrics, "投影", item["projection"])
        _metric(metrics, "成图有效显示像元", item["display_pixels"], "px")
        _metric(metrics, "制图预检提示", item["qa_count"])
    if kind == "report":
        _metric(metrics, "要素数", item["dataset_count"] if item["dataset_count"] is not None else item["summary_count"])
    if kind in ("vector", "raster", "report"):
        count = item["returned_rows"] if item["returned_rows"] is not None else item["rows"]
        if count is None:
            count = item["report_rows"]
        _metric(metrics, "统计记录", count)
    if kind in ("vector", "raster") and row["publish_layer"] and row["output_layer_id"]:
        layer = next((layer for layer in project.layers if layer.id == row["output_layer_id"]
                      and layer.resource.kind == "artifact" and layer.resource.id == artifact_id
                      and not layer.source_revision), None)
        if layer is not None:
            result.update(output_layer_id=layer.id, resource=layer.resource.model_dump(mode="json"))
    return result


def catalog(repo, project_id):
    with repo.store._connect() as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN")
        project = repo._project(connection, project_id)
        rows = connection.execute(
            f"SELECT {TASK_FIELDS} FROM gis_tasks WHERE {TASK_SCOPE} ORDER BY rowid DESC LIMIT ?",
            (project_id, LIMIT + 1),
        ).fetchall()
        return {"project_id": project.id, "results": [_record(connection, project, row) for row in rows[:LIMIT]],
                "truncated": len(rows) > LIMIT}


# Deliberate numeric aggregate-only table preview. DatasetSummary from db.query
# or arbitrary vector attributes may contain user records; do not preload them.
AGGREGATE_COLUMNS = {
    "raster.otsu": ("category", "pixel_count", "area_km2", "share_pct"),
    "raster.stats": ("category", "class_value", "pixel_count", "area_km2", "share_pct"),
    "raster.jenks": ("class", "lower", "upper", "count", "area_km2"),
    "raster.governance_grid": ("shortboard_count", "grids", "valid_km2"),
    "raster.change_matrix": ("code", "from_class", "to_class", "pixel_count", "area_km2", "share_pct"),
}


def _aggregate_table_preview(connection, artifact_id, tool_id):
    approved = AGGREGATE_COLUMNS.get(tool_id)
    if not approved:
        return None
    lengths = connection.execute(
        "SELECT json_array_length(body,'$.metadata.report.columns'),json_array_length(body,'$.metadata.report.rows') "
        "FROM artifacts WHERE id=? AND json_type(body,'$.metadata.report.columns')='array' AND json_type(body,'$.metadata.report.rows')='array'",
        (artifact_id,),
    ).fetchone()
    if not lengths or not (0 < lengths[0] <= 32 and lengths[1] > 0):
        return None
    # Match actual report columns and keep source order, bounded to five columns.
    # Only fixed approved numeric names can be used to construct JSON paths.
    names = connection.execute(
        "SELECT columns.value FROM artifacts,json_each(body,'$.metadata.report.columns') AS columns "
        "WHERE artifacts.id=? AND columns.type='text' AND columns.value IN (" + ",".join("?" for _ in approved) + ") ORDER BY columns.key LIMIT 5",
        (artifact_id, *approved),
    ).fetchall()
    columns = list(dict.fromkeys(row[0] for row in names))
    if not columns:
        return None
    fields = []
    for row in range(min(5, lengths[1])):
        for col in columns:
            fields.append(_number_expr(f"$.metadata.report.rows[{row}].{col}", f"v{len(fields)}"))
    values = connection.execute("SELECT " + ",".join(fields) + " FROM artifacts WHERE id=?", (artifact_id,)).fetchone()
    rows, i = [], 0
    for _ in range(min(5, lengths[1])):
        row = {}
        for col in columns:
            value = values[i]
            row[col] = value if finite_web_number(value) else None
            i += 1
        rows.append(row)
    return {"columns": columns, "rows": rows, "total_rows": lengths[1], "total_columns": lengths[0]}



def exact_result(repo, project_id, task_id):
    with repo.store._connect() as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN")
        project = repo._project(connection, project_id)
        row = connection.execute(f"SELECT {TASK_FIELDS} FROM gis_tasks WHERE {TASK_SCOPE} AND id=?",
                                 (project_id, task_id)).fetchone()
        if row is None:
            raise ToolError("project task not found", 404)
        result = _record(connection, project, row)
        if result["artifact_id"]:
            preview = _aggregate_table_preview(connection, result["artifact_id"], result["tool_id"])
            if preview is not None:
                result["table_preview"] = preview
        return {"project_id": project.id, "result": result}


def map_asset(repo, project_id, task_id, format_name, *, preview=False):
    """Only the selected task's immutable registered map assets are served.

    Do not accept a caller-selected artifact ID, path or URL, even if valid
    elsewhere in the same store. Scope and media type are checked first.
    """
    with repo.store._connect() as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN")
        repo._project(connection, project_id)
        row = connection.execute(f"SELECT {TASK_FIELDS} FROM gis_tasks WHERE {TASK_SCOPE} AND id=?",
                                 (project_id, task_id)).fetchone()
        if row is None or row["status"] != "succeeded" or not row["artifact_id"]:
            raise ToolError("completed project map not found", 404)
        artifact_id = row["artifact_id"]
        info = connection.execute("SELECT json_extract(body,'$.type'),json_extract(body,'$.format') FROM artifacts WHERE id=?",
                                  (artifact_id,)).fetchone()
        if not info or info[0] != "MapLayout":
            raise ToolError("completed project map not found", 404)
        fmt, can_preview = _map_assets(connection, artifact_id, info[1])
        if (preview and not can_preview) or (not preview and format_name != fmt):
            raise ToolError("registered map asset not found", 404)
        asset = connection.execute("SELECT blob,media_type FROM artifact_assets WHERE artifact_id=? AND name=?",
                                   (artifact_id, "map." + format_name)).fetchone()
        if asset is None or asset[1] != MEDIA[format_name]:
            raise ToolError("registered map asset not found", 404)
        if format_name == "png" and not asset[0].startswith(b"\x89PNG\r\n\x1a\n"):
            raise ToolError("registered map preview is invalid", 422)
        return bytes(asset[0]), asset[1]
