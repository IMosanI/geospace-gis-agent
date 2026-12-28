"""Current desktop-capable outputs, not a dump of all project layers or tasks."""
import json


def completed_layers(repo, project_id):
    # Read the project, immutable task publications and successful model outputs
    # in one DB snapshot. Polling must not load pixels, geometries or model graphs.
    with repo.store._connect() as connection:
        connection.execute("BEGIN")
        project = repo._project(connection, project_id)
        task_outputs = connection.execute("""
            SELECT json_extract(record,'$.output_layer_id'),json_extract(record,'$.artifact_id')
            FROM gis_tasks WHERE project_id=? AND status='succeeded'
              AND json_extract(record,'$.model_run_id') IS NULL
              AND coalesce(json_extract(record,'$.publish_layer'), 1) = 1
              AND json_extract(record,'$.output_layer_id') IS NOT NULL
              AND json_extract(record,'$.artifact_id') IS NOT NULL
            ORDER BY rowid DESC LIMIT 100
            """, (project_id,))
        # A standalone task only ever receives output_layer_id in the
        # Feature / FeatureCollection / RasterResult publication path.
        pairs = {(layer_id, artifact_id) for layer_id, artifact_id in task_outputs}
        # Model tables are lazy. A read-only poll must not initialize them.
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gis_model_runs'").fetchone():
            rows = connection.execute("""
                SELECT json_extract(record,'$.outputs') FROM gis_model_runs
                WHERE project_id=? AND status='succeeded' ORDER BY rowid DESC LIMIT 50
                """, (project_id,))
            for row in rows:
                for output in json.loads(row[0] or '[]'):
                    if output.get("kind") in ("vector", "raster") and output.get("layer_id") and output.get("artifact_id"):
                        pairs.add((output["layer_id"], output["artifact_id"]))

        return [layer.model_dump(mode="json", exclude={"legacy_source"}) for layer in project.layers
                if layer.resource.kind == "artifact" and not layer.source_revision
                and (layer.id, layer.resource.id) in pairs
                and connection.execute("SELECT 1 FROM artifacts WHERE id=?", (layer.resource.id,)).fetchone()]
