"""GIS metadata persistence and atomic task/artifact publication."""

import hashlib
import json
from datetime import datetime, timezone
from uuid import uuid4

from .desktop_sessions import DesktopSessions
from .map_links import MapLinks
from .data import describe_collection
from .registry import ToolError, get_registration
from .schemas import DataRef
from .store import Store
from .workspace_models import LayerRecord, ProjectRecord, ResourceRef, TaskEvent, TaskRecord
from .layer_styles import next_vector_style


def fit_first_layer(project, bounds):
    """Persist a usable initial camera for headless imports. Hosts fit their viewport."""
    if project.layers or not bounds:
        return
    import math
    west, south, east, north = bounds
    if not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90):
        return
    def mercator_y(lat):
        return math.asinh(math.tan(math.radians(max(-85, min(85, lat)))))
    y0, y1 = mercator_y(south), mercator_y(north)
    span = max(math.radians(east - west), y1 - y0, 1e-8)
    project.view.center = ((east + west) / 2, math.degrees(math.atan(math.sinh((y0 + y1) / 2))))
    project.view.zoom = min(16, max(0, math.log2(2 * math.pi / span)))


def now():
    return datetime.now(timezone.utc)


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def version(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def raster_preview_version(layer):
    return version([layer.resource.model_dump(mode="json"), layer.style.raster.model_dump(mode="json")])


def spatial_artifact(body):
    if body.get("type") in ("Feature", "FeatureCollection"):
        return "vector"
    if body.get("type") == "RasterResult":
        return "raster"
    raise ToolError("only vector or raster resources can become map layers")


class WorkspaceStore:
    def __init__(self, store: Store):
        self.store = store
        self.desktop_sessions = DesktopSessions()
        self.map_links = MapLinks()
        with store._connect() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS gis_connections(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,record TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS gis_project_sources(project_id TEXT NOT NULL,source_id TEXT NOT NULL,PRIMARY KEY(project_id,source_id));
                CREATE TABLE IF NOT EXISTS gis_project_stac(project_id TEXT NOT NULL,record_id TEXT NOT NULL,PRIMARY KEY(project_id,record_id));
                CREATE TABLE IF NOT EXISTS gis_wms_connections(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,record TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS gis_gee_scenes(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,record TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS gis_wms_resources(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,connection_id TEXT NOT NULL,record TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS gis_source_imports(project_id TEXT NOT NULL,request_key TEXT NOT NULL,request_hash TEXT NOT NULL,receipt TEXT NOT NULL,PRIMARY KEY(project_id,request_key));
                CREATE TABLE IF NOT EXISTS gis_map_history(id TEXT PRIMARY KEY,record BLOB NOT NULL);
                CREATE TABLE IF NOT EXISTS gis_projects (id TEXT PRIMARY KEY, record TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS gis_package_imports(request_key TEXT PRIMARY KEY,fingerprint TEXT NOT NULL,receipt TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS gis_layer_bin(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL, layer TEXT NOT NULL,
                    position INTEGER NOT NULL, removed TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS gis_files(
                    project_id TEXT NOT NULL, path TEXT NOT NULL, version INTEGER NOT NULL, data BLOB NOT NULL,
                    created TEXT NOT NULL, trashed INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(project_id,path,version));
                CREATE TABLE IF NOT EXISTS gis_tasks (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES gis_projects(id),
                    request_key TEXT NOT NULL, request_hash TEXT NOT NULL,
                    status TEXT NOT NULL, record TEXT NOT NULL,
                    lease_token TEXT, lease_until REAL, UNIQUE(project_id,request_key)
                );
                CREATE TABLE IF NOT EXISTS gis_pipeline_runs (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES gis_projects(id),
                    request_key TEXT, request_hash TEXT NOT NULL, status TEXT NOT NULL, record TEXT NOT NULL,
                    UNIQUE(project_id,request_key)
                );
                CREATE INDEX IF NOT EXISTS gis_pipeline_active ON gis_pipeline_runs(status);
                CREATE TABLE IF NOT EXISTS gis_drawings (
                    project_id TEXT NOT NULL REFERENCES gis_projects(id), request_key TEXT NOT NULL,
                    request_hash TEXT NOT NULL, receipt TEXT NOT NULL, PRIMARY KEY(project_id,request_key)
                );
                CREATE TABLE IF NOT EXISTS gis_browser_receipts(task_id TEXT PRIMARY KEY REFERENCES gis_tasks(id),lease_token TEXT NOT NULL,fingerprint TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS gis_tasks_queue ON gis_tasks(status,project_id);
                CREATE INDEX IF NOT EXISTS gis_tasks_succeeded_artifact
                    ON gis_tasks(project_id, status, json_extract(record, '$.artifact_id'));
                CREATE TABLE IF NOT EXISTS gis_task_cache(
                    project_id TEXT NOT NULL REFERENCES gis_projects(id),
                    cache_key TEXT NOT NULL,
                    artifact_id TEXT NOT NULL,
                    tool_id TEXT NOT NULL,
                    tool_version TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(project_id, cache_key)
                );
                CREATE TABLE IF NOT EXISTS gis_task_events (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL REFERENCES gis_tasks(id), event TEXT NOT NULL
                );
            """)

    def _project(self, c, project_id):
        row = c.execute("SELECT record FROM gis_projects WHERE id=?", (project_id,)).fetchone()
        if not row:
            raise ToolError("project not found", 404)
        return ProjectRecord.model_validate_json(row[0])

    def _save_project(self, c, project, command=()):
        from .map_commands import record
        original = self._project(c,project.id)
        if project.workspace:
            from .workspace_models import PaneLayer
            previous = {layer.id:layer for layer in original.layers}
            known = {layer.id:layer for layer in project.layers}
            for pane in project.workspace.panes:
                pane.layers = [row for row in pane.layers if row.layer_id in known]
                for row in pane.layers:
                    if row.layer_id in previous and known[row.layer_id].resource != previous[row.layer_id].resource:
                        row.style_override = None
                if pane.view.terrain_source not in ('auto','none') and pane.view.terrain_source not in known:
                    pane.view.terrain_source = 'auto'
                if pane.id==project.workspace.active_pane_id:
                    pane.layers.extend(PaneLayer(layer_id=k,visible=v.visible) for k,v in known.items() if k not in previous)
            for group in project.workspace.groups:
                group.members = [k for k in group.members if k in known]
        if not command and project == original:
            return
        from .project_sync import track
        track(c,original,project,command)
        record(c,original,project,*command)
        project.revision += 1
        project.updated_at = now()
        c.execute("UPDATE gis_projects SET record=? WHERE id=?", (project.model_dump_json(), project.id))

    def create_project(self, request):
        project = ProjectRecord(id=str(uuid4()), name=request.name, created_at=now(), updated_at=now())
        with self.store._connect() as c:
            c.execute("INSERT INTO gis_projects VALUES (?,?)", (project.id, project.model_dump_json()))
        return project

    def list_projects(self):
        with self.store._connect() as c:
            rows = c.execute("SELECT record FROM gis_projects ORDER BY rowid DESC LIMIT 100").fetchall()
        return [ProjectRecord.model_validate_json(r[0]) for r in rows]

    def require_project_id(self, project_id):
        """Verify a map-link scope without serializing every layer on each poll."""
        with self.store._connect() as c:
            if not c.execute("SELECT 1 FROM gis_projects WHERE id=?", (project_id,)).fetchone():
                raise ToolError("project not found", 404)

    def get_project(self, project_id):
        with self.store._connect() as c:
            return self._project(c, project_id)

    def resource_info(self, ref, *, metadata_only=False, with_display=False):
        if ref.kind == 'gee-scene':
            from .earthengine.storage import get
            descriptor=get(self.store,ref)
            info={'kind':'cloud','descriptor':descriptor,'version':descriptor['version']}
        elif ref.kind == 'wms':
            from .wms import get_wms_resource
            descriptor = get_wms_resource(self, ref.id)
            info = {'kind': 'wms', 'descriptor': descriptor.model_dump(mode='json'), 'version': descriptor.version}
        elif metadata_only and ref.kind in ('dataset', 'raster'):
            from .schemas import DatasetDescriptor
            from .resource_models import RasterDescriptor
            table, model, kind = ('datasets', DatasetDescriptor, 'vector') if ref.kind == 'dataset' else ('raster_datasets', RasterDescriptor, 'raster')
            with self.store._connect() as connection:
                if ref.kind == 'raster':
                    row = connection.execute('SELECT descriptor FROM raster_datasets WHERE id=? UNION ALL SELECT descriptor FROM managed_rasters WHERE id=?', (ref.id, ref.id)).fetchone()
                else:
                    row = connection.execute(f'SELECT descriptor FROM {table} WHERE id=?', (ref.id,)).fetchone()
            if row is None:
                raise ToolError('reference resource is unavailable', 404)
            descriptor = model.model_validate_json(row[0])
            info = {'kind': kind, 'descriptor': descriptor.model_dump(mode='json'), 'version': descriptor.version}
        elif ref.kind == "dataset":
            item = self.store.get_dataset(ref.id)
            if not item:
                raise ToolError("dataset not found", 404)
            descriptor, _ = item
            info = {"kind": "vector", "descriptor": descriptor.model_dump(mode="json"), "version": descriptor.version}
        elif ref.kind == "raster":
            try:
                item = self.store.get_raster(ref.id)
            except ValueError:
                raise ToolError("managed raster file is unavailable", 404) from None
            if not item:
                raise ToolError("raster not found", 404)
            descriptor, _ = item
            info = {"kind": "raster", "descriptor": descriptor.model_dump(mode="json"), "version": descriptor.version}
            if with_display:
                from .raster_display import default_display
                info['display'] = default_display(*item)
        else:
            item = self.store.get_artifact(ref.id)
            if not item:
                raise ToolError("artifact not found", 404)
            body, media = item
            kind = spatial_artifact(body)
            if kind == "vector":
                fc = body if body["type"] == "FeatureCollection" else {"type": "FeatureCollection", "features": [body]}
                descriptor = describe_collection("Analysis result", fc).model_dump(mode="json")
            else:
                descriptor = body["raster"]
            descriptor["id"] = ref.id if kind == "vector" else descriptor["id"]
            if kind == "vector":
                with self.store._connect() as c:
                    created = c.execute("SELECT created_at FROM runs WHERE artifact_id=? LIMIT 1", (ref.id,)).fetchone()
                descriptor["created_at"] = created[0] if created else None
            info = {"kind": kind, "descriptor": descriptor, "version": version(body), "media_type": media}
            if kind == "raster":
                info["preview"] = body["preview"]
                # Older results always published a band=1 URL, even without a band choice.
                from .raster_core import SOURCE_PREVIEW_ROLES
                if descriptor.get("role", "generic") in SOURCE_PREVIEW_ROLES and "selected_band" not in body.get("metadata", {}):
                    info["preview"] = {**body["preview"], "url": f"/v1/rasters/{descriptor['id']}/preview.png"}
        if info["version"] != ref.version:
            raise ToolError("resource version mismatch", 409)
        return info

    def validate_layer_style(self, resource, style):
        if style.wms is not None:
            info = self.resource_info(resource, metadata_only=True)
            if info['kind'] != 'wms':
                raise ToolError('WMS服务样式只适用于WMS图层', 422)
            if style.wms.style and style.wms.style not in info['descriptor']['styles']:
                raise ToolError('请选择服务提供的WMS样式', 422)
        if style.classification is not None:
            from .vector_style import resource_collection, validate_classification
            info = self.resource_info(resource, metadata_only=True)
            if info['kind'] != 'vector':
                raise ToolError('数值分级仅适用于矢量图层', 422)
            validate_classification(resource_collection(self, resource), style.classification)
        if style.extrusion is not None:
            from .vector_style import resource_collection, validate_extrusion
            info = self.resource_info(resource, metadata_only=True)
            if info['kind'] != 'vector':
                raise ToolError('三维拉伸仅适用于矢量图层', 422)
            if style.extrusion.enabled:
                validate_extrusion(resource_collection(self, resource), style.extrusion)
        if style.raster is None:
            return
        info = self.resource_info(resource)
        if info["kind"] != "raster":
            raise ToolError("raster display settings require a raster layer")
        from .raster_display import validate_display
        try:
            validate_display(style.raster, info["descriptor"]["count"])
        except ValueError as error:
            raise ToolError(str(error)) from error

    def add_layer(self, project_id, request):
        if request.resource.kind=='gee-scene':raise ToolError('云场景未物化为栅格，不能直接作为地图分析图层。')
        if request.resource.kind == 'wms':
            from .wms import get_wms_resource
            get_wms_resource(self, request.resource.id, project_id)
        info = self.resource_info(request.resource, with_display='style' not in request.model_fields_set)
        self.validate_layer_style(request.resource, request.style)
        layer = LayerRecord(**request.model_dump(), id=str(uuid4()), project_id=project_id, created_at=now())
        with self.store._connect() as c:
            c.execute("BEGIN IMMEDIATE")
            project = self._project(c, project_id)
            if len(project.layers) >= 100:
                raise ToolError("project supports at most 100 layers", 413)
            if info['kind'] == 'vector' and 'style' not in request.model_fields_set:
                layer.style = next_vector_style(project.layers)
            if 'display' in info:
                layer.style.raster = info['display']
            fit_first_layer(project, info['descriptor'].get('bbox') or info['descriptor'].get('bounds'))
            project.layers.append(layer)
            self._save_project(c, project)
        return project

    def save_drawing(self,project_id,request):
        if request.style.raster is not None:
            raise ToolError("raster display settings require a raster layer")
        if request.style.classification is not None:
            from .vector_style import validate_classification
            validate_classification(request.geojson, request.style.classification)
        from copy import deepcopy
        from .geometry import checked_collection
        fingerprint = version(request.model_dump(mode='json',exclude={'request_key'}))
        with self.store._connect() as c:
            c.execute('BEGIN IMMEDIATE')
            project = self._project(c,project_id)
            saved = c.execute('SELECT request_hash,receipt FROM gis_drawings WHERE project_id=? AND request_key=?',(project_id,request.request_key)).fetchone()
            if saved:
                if saved[0] != fingerprint: raise ToolError('drawing request_key belongs to different input',409)
                return json.loads(saved[1])
            if len(project.layers) >= 100: raise ToolError('project supports at most 100 layers',413)
            collection = deepcopy(request.geojson)
            features = collection.get('features')
            if collection.get('type') != 'FeatureCollection' or not isinstance(features,list) or not 1 <= len(features) <= 1000:
                raise ToolError('drawing requires 1..1000 point, line or polygon features')
            if any(not isinstance(f,dict) or not isinstance(f.get('geometry'),dict) or f['geometry'].get('type') not in ('Point','LineString','Polygon') for f in features):
                raise ToolError('drawing supports Point, LineString and Polygon')
            origin = {'kind':'map_drawing','project_id':project_id,'source_crs':'EPSG:4326','created_at':now().isoformat()}
            metadata = collection.setdefault('metadata',{})
            if not isinstance(metadata,dict): raise ToolError('drawing metadata must be an object')
            metadata['origin'] = origin
            try:
                collection = checked_collection(collection)
                for feature in collection['features']:
                    geometry=feature['geometry']
                    paths=[geometry['coordinates']] if geometry['type']=='LineString' else geometry['coordinates'] if geometry['type']=='Polygon' else []
                    if any(abs(a[0]-b[0])>180 for path in paths for a,b in zip(path,path[1:])):
                        raise ToolError('drawing crosses the antimeridian; split it into separate features')
                descriptor = describe_collection(request.name,collection).model_copy(update={'provenance':origin})
            except ValueError as error:
                raise ToolError(str(error)) from error
            resource = ResourceRef(kind='dataset',id=descriptor.id,version=descriptor.version)
            layer = LayerRecord(id=str(uuid4()),project_id=project_id,name=request.name,resource=resource,style=request.style,created_at=now())
            if 'style' not in request.model_fields_set:
                layer.style = next_vector_style(project.layers)
            self.store._save_dataset_in(c,descriptor,collection)
            project.layers.append(layer); self._save_project(c,project)
            receipt = {'project_id':project_id,'layer_id':layer.id,'resource':resource.model_dump(mode='json'),'descriptor':descriptor.model_dump(mode='json')}
            c.execute('INSERT INTO gis_drawings VALUES (?,?,?,?)',(project_id,request.request_key,fingerprint,canonical(receipt)))
        return receipt

    def update_project(self, project_id, request):
        with self.store._connect() as c:
            c.execute("BEGIN IMMEDIATE")
            project = self._project(c, project_id)
            from .project_sync import compatible
            fields = request.model_fields_set - {'revision'}
            needs = (('structure','camera') if fields=={'view'} else
                     ('structure','style') if fields=={'layer_visibility'} else ())
            if project.revision != request.revision and (not needs or not compatible(project, request.revision, *needs)):
                raise ToolError("project changed; reload before editing", 409)
            if request.name is not None:
                project.name = request.name
            if request.view is not None:
                project.view = request.view
                if project.workspace:
                    project.workspace.panes[0].view = request.view
            if request.workspace is not None:
                by_id = {layer.id: layer for layer in project.layers}
                try:
                    workspace = request.workspace.remap({k:k for k in by_id})
                except KeyError:
                    raise ToolError('图面引用了不存在的图层',422)
                existing = {(pane.id,row.layer_id):row.style_override for pane in project.workspace.panes for row in pane.layers} if project.workspace else {}
                for pane in workspace.panes:
                    for entry in pane.layers:
                        if entry.style_override and entry.style_override != existing.get((pane.id,entry.layer_id)):
                            self.validate_layer_style(by_id[entry.layer_id].resource, entry.style_override)
                project.workspace = workspace
                project.view = workspace.panes[0].view
            if request.layer_order is not None:
                by_id = {l.id: l for l in project.layers}
                if len(request.layer_order) != len(by_id) or set(request.layer_order) != set(by_id):
                    raise ToolError("layer_order must be an exact permutation")
                project.layers = [by_id[i] for i in request.layer_order]
            if request.layer_visibility is not None:
                known_ids = {l.id for l in project.layers}
                if any(layer_id not in known_ids for layer_id in request.layer_visibility):
                    raise ToolError("layer not found in project", 404)
                for layer in project.layers:
                    if layer.id in request.layer_visibility:
                        layer.visible = request.layer_visibility[layer.id]
            self._save_project(c, project)
        return project

    def update_layer(self, project_id, layer_id, request=None, *, revision=None, delete=False):
        with self.store._connect() as c:
            c.execute("BEGIN IMMEDIATE")
            project = self._project(c, project_id)
            from .project_sync import compatible
            if (project.revision != revision if delete else not compatible(project, request.revision, "structure", "style")):
                raise ToolError("project changed; reload before editing", 409)
            layer = next((l for l in project.layers if l.id == layer_id), None)
            if layer is None:
                raise ToolError("layer not found in project", 404)
            if delete:
                if project.view.terrain_source == layer_id:
                    project.view.terrain_source = "auto"
                project.layers = [l for l in project.layers if l.id != layer_id]
            else:
                patch = request.model_dump(exclude_none=True, exclude={"revision"})
                layer = LayerRecord.model_validate({**layer.model_dump(), **patch})
                self.validate_layer_style(layer.resource, layer.style)
                project.layers = [layer if l.id == layer_id else l for l in project.layers]
            self._save_project(c, project)
        return project

    def _layer_summary(self, kind, descriptor):
        if kind == "raster":
            bands = descriptor.get("bands") or []
            return {
                "crs": descriptor.get("crs"),
                "bounds": descriptor.get("bounds"),
                "width": descriptor.get("width"),
                "height": descriptor.get("height"),
                "count": descriptor.get("count"),
                "role": descriptor.get("role", "generic"),
                "bands": [f"{b.get('index', idx + 1)}:{b.get('name', 'Band')}" for idx, b in enumerate(bands)],
            }
        if kind == "vector":
            fields = descriptor.get("fields") or []
            return {
                "crs": descriptor.get("crs", "EPSG:4326"),
                "bounds": descriptor.get("bounds") or descriptor.get("bbox"),
                "feature_count": descriptor.get("feature_count"),
                "geometry_types": descriptor.get("geometry_types", []),
                "fields": [f"{f.get('name')}:{f.get('type')}" for f in fields[:40]],
            }
        return {
            "bounds": descriptor.get("bounds"),
            "layer_name": descriptor.get("layer_name"),
            "styles": descriptor.get("styles", []),
        }

    def project_context(self, project_id, *, detail="full"):
        project = self.get_project(project_id)
        result = project.model_dump(mode="json")
        sessions = self.desktop_sessions.list(project)
        if sessions:
            result["desktop_sessions"] = sessions
        from .layer_resources import availability
        from .project_references import layer_reference_version
        for layer, record in zip(result["layers"], project.layers):
            status = availability(self, record)
            layer.update(availability=status['status'], kind=status['kind'])
            layer['reference_version'] = layer_reference_version(record)
            if status['status'] == 'ready':
                info = self.resource_info(record.resource, metadata_only=True)
                if detail == "summary":
                    layer["summary"] = self._layer_summary(status["kind"], info["descriptor"])
                else:
                    layer['descriptor'] = info['descriptor']
            else:
                layer['source_error'] = status['reason']
        from .database.storage import list_connections
        from .database.manager import manager_for
        from .earthengine.storage import list_scenes
        scenes = list_scenes(self, project_id)
        if detail == "summary":
            result["earthengine_scenes"] = [
                {k: s[k] for k in ("id", "collection_id", "datetime", "reference", "bbox") if k in s}
                for s in scenes
            ]
        else:
            result["earthengine_scenes"] = scenes
        result["connections"]=[{**item,"connected":manager_for(self.store).connected(item["id"])} for item in list_connections(self.store,project_id)]
        return result

    def layer_content(self, project_id, layer_id):
        project = self.get_project(project_id)
        layer = next((l for l in project.layers if l.id == layer_id), None)
        if layer is None:
            raise ToolError("layer not found in project", 404)
        resource = layer.resource.model_dump(mode="json")
        info = self.resource_info(layer.resource)
        if info['kind'] == 'wms':
            from .wms import get_wms_resource, get_connection
            descriptor = get_wms_resource(self, layer.resource.id, project_id)
            return {'kind': 'wms', 'resource': resource, 'descriptor': descriptor.model_dump(mode='json'),
                    'bounds': descriptor.bounds, 'display_only': True,
                    'connection_revision':get_connection(self,project_id,descriptor.connection_id).revision}
        if info["kind"] == "raster":
            descriptor = info["descriptor"]
            rid = descriptor["id"]
            preview = info.get("preview", {"url": f"/v1/rasters/{rid}/preview.png", "bounds": descriptor["bounds"]})
            display = layer.style.raster
            if display is not None:
                preview = {"url": f"/v1/projects/{project_id}/layers/{layer_id}/preview.png", "bounds": descriptor["bounds"]}
            return {"kind": "raster", "resource": resource, "descriptor": descriptor, "preview_url": preview["url"], "bounds": preview["bounds"],
                    "preview_raster_style": display.model_dump(mode="json") if display else None,
                    "preview_style_version": raster_preview_version(layer) if display else None,
                    "download_url": "/v1/rasters/" + rid + "/download.tif"}
        if layer.resource.kind == "dataset":
            body = self.store.get_dataset(layer.resource.id)[1]
        else:
            body = self.store.get_artifact(layer.resource.id)[0]
        if body["type"] == "Feature":
            body = {"type": "FeatureCollection", "features": [body]}
        return {"kind": "vector", "resource": resource, "descriptor": info["descriptor"], "geojson": body}

    def layer_preview(self, project_id, layer_id, legend=None, expected_style=None, pane_id=None):
        project = self.get_project(project_id)
        layer = next((value for value in project.layers if value.id == layer_id), None)
        if layer is None:
            raise ToolError("layer not found in project", 404)
        if pane_id:
            pane = next((p for p in project.workspace.panes if p.id==pane_id),None) if project.workspace else None
            row = next((e for e in pane.layers if e.layer_id==layer_id),None) if pane else None
            if row is None:
                raise ToolError('该图面未引用此图层',404)
            if row.style_override:
                layer = layer.model_copy(update={'style':row.style_override})
        if expected_style and (layer.style.raster is None or expected_style != raster_preview_version(layer)):
            raise ToolError("图层预览样式已更新，请重新读取图层", 409)
        info = self.resource_info(layer.resource)
        if info["kind"] != "raster":
            raise ToolError("preview requires a raster layer")
        if layer.style.raster is None:
            raise ToolError("layer uses its original resource preview")
        item = self.store.get_raster(info["descriptor"]["id"])
        if item is None:
            raise ToolError("raster not found", 404)
        from .raster_display import render_preview
        try:
            return render_preview(item[1], item[0], layer.style.raster, legend=legend)
        except ValueError as error:
            raise ToolError(str(error)) from error

    def _task(self, c, project_id, task_id):
        row = c.execute("SELECT record FROM gis_tasks WHERE id=? AND project_id=?", (task_id, project_id)).fetchone()
        if not row:
            raise ToolError("task not found in project", 404)
        return TaskRecord.model_validate_json(row[0])

    def _save_task(self, c, task, detail=None):
        task.updated_at = now()
        c.execute("UPDATE gis_tasks SET status=?,record=? WHERE id=?", (task.status, task.model_dump_json(), task.id))
        event = {"task_id": task.id, "status": task.status, "at": task.updated_at.isoformat(), "detail": detail}
        c.execute("INSERT INTO gis_task_events(task_id,event) VALUES (?,?)", (task.id, canonical(event)))

    def attach_output(self, c, project, task, artifact, name, *, append=False):
        # The saved artifact is the result. Map publication is an optional side effect.
        task.output_kind = artifact.get('type')
        task.output_resource = ResourceRef(kind='artifact', id=task.artifact_id, version=version(artifact))
        task.empty_result = bool((artifact.get('metadata') or {}).get('empty_result')) or (
            task.output_kind=='FeatureCollection' and not artifact.get('features'))
        if not task.publish_layer or task.output_kind not in ('Feature','FeatureCollection','RasterResult'):
            return
        c.execute('SAVEPOINT publish_layer')
        try:
            task.output_layer_id = self._publish_artifact_layer(c, project, task.artifact_id, artifact, name, append=append)
        except (ToolError, ValueError) as exc:
            c.execute('ROLLBACK TO publish_layer')
            task.publication_error = str(exc)[:500]
        finally:
            c.execute('RELEASE publish_layer')

    def _publish_artifact_layer(self, c, project, artifact_id, artifact, name, *, append=False):
        if len(project.layers) >= 100:
            raise ToolError("project supports at most 100 layers", 413)
        layer = LayerRecord(
            id=str(uuid4()),
            project_id=project.id,
            name=name,
            visible=len(project.layers) < 10,
            resource=ResourceRef(kind="artifact", id=artifact_id, version=version(artifact)),
            created_at=now(),
        )
        if artifact.get("type") in ("Feature", "FeatureCollection"):
            layer.style = next_vector_style(project.layers)
        project.layers.insert(len(project.layers) if append else 0, layer)
        self._save_project(c, project)
        return layer.id

    def _lookup_resource_version(self, ref):
        if ref.kind == 'gee-scene':
            from .earthengine.storage import get
            return get(self.store, ref)['version']
        if ref.kind == 'wms':
            from .wms import get_wms_resource
            return get_wms_resource(self, ref.id).version
        if ref.kind == 'dataset':
            from .schemas import DatasetDescriptor
            with self.store._connect() as connection:
                row = connection.execute('SELECT descriptor FROM datasets WHERE id=?', (ref.id,)).fetchone()
            if row is None:
                raise ToolError('reference dataset is unavailable', 404)
            return DatasetDescriptor.model_validate_json(row[0]).version
        if ref.kind == 'raster':
            from .resource_models import RasterDescriptor
            with self.store._connect() as connection:
                row = connection.execute(
                    'SELECT descriptor FROM raster_datasets WHERE id=? UNION ALL SELECT descriptor FROM managed_rasters WHERE id=?',
                    (ref.id, ref.id),
                ).fetchone()
            if row is None:
                raise ToolError('reference raster is unavailable', 404)
            return RasterDescriptor.model_validate_json(row[0]).version
        stored = self.store.get_artifact(ref.id)
        if stored is None:
            raise ToolError('reference artifact is unavailable', 404)
        return version(stored[0])

    def freeze_inputs(self, project, registration, data, implementation, raw):
        """Bind only declared resource slots. Never reinterpret user attributes."""
        from copy import deepcopy
        from .reference_paths import entries
        frozen = deepcopy(raw)
        refs = []
        for path, slot, value in entries(registration, frozen):
            name, _, index = path.partition(':')
            ref = getattr(data, name)
            if index:
                ref = ref[int(index)]
            if ref.kind == 'connection':
                continue
            actual = self._lookup_resource_version(ref)
            if getattr(ref, 'version', None) not in (None, actual):
                raise ToolError(f'{path} resource version changed ({ref.version} → {actual}); 请使用本工程当前版本重新预检', 409)
            value['version'] = actual
            refs.append(ResourceRef(kind=ref.kind, id=ref.id, version=actual))
        if getattr(data,'dataset_id',None):
            ref=DataRef(kind='dataset', id=data.dataset_id)
            refs.append(ResourceRef(kind=ref.kind,id=ref.id,version=self._lookup_resource_version(ref)))
        # Detect rebinding even if an old artifact remains usable by ID.
        inputs={(ref.kind,ref.id) for ref in refs}
        bound=sorted((layer.id,layer.resource.version) for layer in project.layers
                     if (layer.resource.kind,layer.resource.id) in inputs)
        token = version([project.id, registration.spec.id, registration.spec.version, implementation,
                         frozen, [ref.model_dump() for ref in refs], bound])
        return frozen, refs, token

    def validate_frozen_task(self, task):
        registration=get_registration(task.request.tool_id)
        if registration is None or task.tool_version != registration.spec.version:
            raise ToolError('tool version changed; 工具版本已变化，请重新预检并提交',409)
        for ref in task.input_versions:
            if self._lookup_resource_version(ref)!=ref.version:
                raise ToolError(f'{ref.kind} {ref.id} version changed; 请更新输入并重新预检',409)

    def compute_task_cache_key(self, registration, data, selected_impl, raw_input):
        if (
            registration is None
            or registration.provider == "postgis"
            or registration.spec.id in ("python.run", "python.env")
            or (selected_impl and selected_impl.startswith("browser"))
        ):
            return None
        from .registry import iter_references

        # References are hashed by their effective versions below. Explicit
        # pins and equivalent layer aliases must share one deterministic cache key.
        from copy import deepcopy
        from .reference_paths import entries
        raw_input=deepcopy(raw_input)
        for _,_,ref in entries(registration,raw_input):
            ref.pop('version',None)
        if registration.spec.id == 'qgis.run':
            from .providers.qgis import executable
            if data.algorithm_id not in ('native:fixgeometries','native:dissolve','native:zonalstatisticsfb'):
                return None
            path = executable()
            if not path or not path.is_file():
                return None
            raw_input = [raw_input, str(path), path.stat().st_mtime_ns, path.stat().st_size]
        source_versions = []
        for slot, ref in iter_references(registration, data):
            if ref.kind == "connection":
                return None
            source_versions.append((slot, ref.kind, ref.id, self._lookup_resource_version(ref)))
        dataset_id = getattr(data, "dataset_id", None)
        if dataset_id is not None:
            ref = ResourceRef(kind="dataset", id=dataset_id, version="lookup")
            source_versions.append(("dataset_id", "dataset", dataset_id, self._lookup_resource_version(ref)))
        return version(
            {
                "tool_id": registration.spec.id,
                "tool_version": registration.spec.version,
                "implementation_id": selected_impl or registration.provider,
                "input": raw_input,
                "sources": source_versions,
            }
        )

    def _lookup_cached_artifact(self, c, project_id, cache_key):
        if not cache_key:
            return None
        row = c.execute(
            "SELECT artifact_id FROM gis_task_cache WHERE project_id=? AND cache_key=?",
            (project_id, cache_key),
        ).fetchone()
        if row is None:
            return None
        artifact_id = row[0]
        stored = self.store.get_artifact(artifact_id)
        if stored is None:
            return None
        body = stored[0]
        if body.get("type") == "RasterResult":
            rid = body.get("raster", {}).get("id")
            if not rid or self.store.get_raster(rid) is None:
                return None
        return artifact_id, body

    def _record_task_cache_in(self, c, project_id, cache_key, artifact_id, tool_id, tool_version):
        if not cache_key or not artifact_id:
            return
        c.execute(
            "INSERT OR REPLACE INTO gis_task_cache VALUES (?,?,?,?,?,?)",
            (project_id, cache_key, artifact_id, tool_id, tool_version, now().isoformat()),
        )

    def create_task(self, project_id, request):
        with self.store._connect() as c:
            c.execute("BEGIN IMMEDIATE")
            return self._create_task_in(c, project_id, request)

    def _create_task_in(self, c, project_id, request, *, model_run_id=None, model_artifacts=()):
        canonical_request = request.model_dump(mode="json", exclude={"request_key"})
        # Preserve pre-implementation & pre-cache retry hashes across service upgrades.
        if canonical_request.get("implementation_id") in (None, "python"):
            canonical_request.pop("implementation_id", None)
        request_hash = version(canonical_request)
        accepted_hashes = {request_hash}
        if canonical_request.get("publish_layer", True) is True:
            accepted_hashes.add(version({k: v for k, v in canonical_request.items() if k != "publish_layer"}))
        if canonical_request.get("use_cache") is False:
            accepted_hashes.add(version({k: v for k, v in canonical_request.items() if k != "use_cache"}))
            if canonical_request.get("publish_layer", True) is True:
                accepted_hashes.add(version({k: v for k, v in canonical_request.items() if k not in ("publish_layer", "use_cache")}))
        project = self._project(c, project_id)
        existing = c.execute("SELECT request_hash,record FROM gis_tasks WHERE project_id=? AND request_key=?", (project_id, request.request_key)).fetchone()
        if existing:
            if existing[0] not in accepted_hashes:
                raise ToolError("request_key already belongs to different input", 409)
            saved = TaskRecord.model_validate_json(existing[1])
            if saved.model_run_id != model_run_id: raise ToolError('task retry key belongs to a different model run',409)
            return saved
        registration = get_registration(request.tool_id)
        if registration is None:
            raise ToolError("unknown tool_id", 404)
        if model_run_id is None:
            from .extensions import require_tool
            require_tool(request.tool_id, self.store, connection=c, implementation_id=request.implementation_id)
        data = registration.model.model_validate(request.input)
        from .implementations import choose
        from .browser_tasks import freeze_execution
        from .workspace_models import task_source_snapshot
        snapshot = task_source_snapshot(project, request)
        execution = freeze_execution(self, c, project, request, data, registration, model_artifacts=model_artifacts)
        selected_impl = request.implementation_id or registration.provider
        if execution is None:
            _, selected_impl = choose(request.tool_id, request.implementation_id, registration.handler, data)
        # Layer/resource membership is explicit, never inferred from another project.
        allowed = {(l.resource.kind, l.resource.id) for l in project.layers}
        for (artifact_id,) in c.execute(
            "SELECT DISTINCT json_extract(record, '$.artifact_id') FROM gis_tasks WHERE project_id=? AND status='succeeded' AND json_extract(record, '$.artifact_id') IS NOT NULL",
            (project_id,),
        ).fetchall():
            if artifact_id:
                allowed.add(("artifact", artifact_id))
        allowed.update(('gee-scene',row[0]) for row in c.execute('SELECT id FROM gis_gee_scenes WHERE project_id=?',(project_id,)))
        allowed.update(model_artifacts)
        allowed.update(("connection",row[0]) for row in c.execute("SELECT id FROM gis_connections WHERE project_id=?",(project_id,)).fetchall())
        from .registry import iter_references
        for slot,ref in iter_references(registration,data):
            if (ref.kind,ref.id) not in allowed:
                raise ToolError('input resource must belong to this project',422)
            if ref.kind=='gee-scene':self.resource_info(ref,metadata_only=True)
        dataset_id = getattr(data, "dataset_id", None)
        if dataset_id is not None and ("dataset", dataset_id) not in allowed:
            raise ToolError("input dataset must belong to this project", 422)
        _, refs, token = self.freeze_inputs(project,registration,data,selected_impl,request.input)
        if request.preflight_token and request.preflight_token != token:
            raise ToolError('预检后输入资源、参数、工具版本或执行引擎已变化，请重新预检',409)
        if request.tool_id=='python.run':
            if model_run_id is not None:raise ToolError('Python scripts require a dedicated reviewed task',409)
            from .python_gis import freeze
            execution=freeze(self,c,project,request,data)
        publish = model_run_id is None and request.publish_layer
        if request.use_cache and execution is None and request.tool_id != "python.run":
            cache_key = self.compute_task_cache_key(registration, data, selected_impl, request.input)
            cached = self._lookup_cached_artifact(c, project_id, cache_key)
            if cached is not None:
                cached_artifact_id, artifact_body = cached
                task = TaskRecord(
                    source_snapshot=snapshot, tool_version=registration.spec.version,
                    id=str(uuid4()),
                    project_id=project_id,
                    request=request,
                    status="succeeded",
                    created_at=now(),
                    updated_at=now(),
                    artifact_id=cached_artifact_id,
                    model_run_id=model_run_id,
                    publish_layer=publish,
                    execution={"cache_hit": True, "cache_key": cache_key, "implementation_id": selected_impl},
                )
                task.input_versions,task.frozen_implementation=refs,selected_impl
                self.attach_output(c,project,task,artifact_body,request.output_name or registration.spec.name)
                c.execute("INSERT INTO gis_tasks(id,project_id,request_key,request_hash,status,record) VALUES (?,?,?,?,?,?)", (task.id, project_id, request.request_key, request_hash, task.status, task.model_dump_json()))
                self._save_task(c, task, "reused cached deterministic artifact")
                return task
        task = TaskRecord(source_snapshot=snapshot, tool_version=registration.spec.version, input_versions=refs, frozen_implementation=selected_impl,
                          id=str(uuid4()), project_id=project_id, request=request, status="queued", created_at=now(), updated_at=now(), model_run_id=model_run_id, publish_layer=publish, execution=execution)
        c.execute("INSERT INTO gis_tasks(id,project_id,request_key,request_hash,status,record) VALUES (?,?,?,?,?,?)", (task.id, project_id, request.request_key, request_hash, task.status, task.model_dump_json()))
        self._save_task(c, task, "accepted")
        return task

    def get_task(self, project_id, task_id):
        with self.store._connect() as c:
            return self._task(c, project_id, task_id)

    def list_tasks(self, project_id, limit=100, offset=0):
        with self.store._connect() as c:
            self._project(c, project_id)
            rows = c.execute("SELECT record FROM gis_tasks WHERE project_id=? ORDER BY rowid DESC LIMIT ? OFFSET ?", (project_id,limit,offset)).fetchall()
        return [TaskRecord.model_validate_json(r[0]) for r in rows]

    def task_events(self, project_id, task_id, after=0):
        with self.store._connect() as c:
            self._task(c, project_id, task_id)
            rows = c.execute("SELECT sequence,event FROM gis_task_events WHERE task_id=? AND sequence>? ORDER BY sequence LIMIT 200", (task_id, after)).fetchall()
        return [TaskEvent(sequence=r[0], **json.loads(r[1])) for r in rows]

    def cancel_task(self, project_id, task_id):
        with self.store._connect() as c:
            c.execute("BEGIN IMMEDIATE")
            task = self._task(c, project_id, task_id)
            if task.status in ("queued", "running"):
                task.status = "cancelled" if task.status == "queued" else "cancelling"
                self._save_task(c, task, "user requested cancellation")
        return task

    def recover_leases(self):
        current = now().timestamp()
        with self.store._connect() as c:
            c.execute("BEGIN IMMEDIATE")
            stale = c.execute("SELECT record FROM gis_tasks WHERE status IN ('running','cancelling') AND lease_until<?", (current,)).fetchall()
            for row in stale:
                task = TaskRecord.model_validate_json(row[0])
                task.status = "cancelled" if task.status == "cancelling" else "queued"
                if task.request.tool_id=='python.run' and task.status=='queued':
                    task.status='failed';task.error='Python执行中断；未自动重放，请检查输出后重新提交。'
                self._save_task(c, task, "expired execution lease; retrying validated GIS computation" if task.status == "queued" else "cancelled after interrupted worker")

    def claim_task(self, lease_seconds=30):
        self.recover_leases()
        current = now().timestamp()
        with self.store._connect() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT record FROM gis_tasks WHERE status='queued' AND COALESCE(json_extract(record,'$.execution.location'),'gis-service')!='browser' AND (COALESCE(json_extract(record,'$.request.tool_id'),'')!='python.run' OR json_extract(record,'$.execution.confirmed')=1) ORDER BY rowid LIMIT 1").fetchone()
            if row is None:
                return None
            task = TaskRecord.model_validate_json(row[0])
            token = str(uuid4())
            task.status = "running"
            task.attempt += 1
            c.execute("UPDATE gis_tasks SET lease_token=?,lease_until=? WHERE id=?", (token, current + lease_seconds, task.id))
            self._save_task(c, task, "GIS worker started")
        return task, token

    def heartbeat(self, task_id, token, lease_seconds=30):
        with self.store._connect() as c:
            row = c.execute("SELECT status,lease_until FROM gis_tasks WHERE id=? AND lease_token=?", (task_id, token)).fetchone()
            if row is None or row[0] not in ("running", "cancelling") or row[1] is None or row[1] < now().timestamp():
                return False
            c.execute("UPDATE gis_tasks SET lease_until=? WHERE id=? AND lease_token=?", (now().timestamp() + lease_seconds, task_id, token))
            return row[0] == "running"

    def settle(self, project_id, task_id, token, status, error=None):
        with self.store._connect() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT status,lease_until FROM gis_tasks WHERE id=? AND lease_token=?", (task_id, token)).fetchone()
            if not row or row[0] not in ("running", "cancelling") or row[1] is None or row[1] < now().timestamp():
                return
            task = self._task(c, project_id, task_id)
            task.status = "cancelled" if row[0] == "cancelling" else status
            task.error = None if task.status == "cancelled" else error
            self._save_task(c, task, error)


class TaskOutputStore(Store):
    # Initialization belongs to the parent service. Constructing an ordinary
    # Store in each worker would apply unrelated workflow-restart recovery.
    def __init__(self, repository, project_id, task_id, token):
        self.path = repository.store.path
        self.repository = repository
        self.project_id, self.task_id, self.token = project_id, task_id, token

    def save_run(self, record, artifact, media_type, *, raster=None, assets=None):
        with self._connect() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT status,lease_until FROM gis_tasks WHERE id=? AND lease_token=?", (self.task_id, self.token)).fetchone()
            if not row or row[0] != "running" or row[1] < now().timestamp():
                raise ToolError("task execution lease expired or task was cancelled", 409)
            task = self.repository._task(c, self.project_id, self.task_id)
            if record.status=='succeeded' and artifact.get('type')=='MapLayout':
                project=self.repository._project(c,self.project_id)
                artifact.setdefault('metadata',{}).update(project_id=project.id,project_name=project.name,task_id=self.task_id)
            if task.execution:
                from .browser_tasks import validate_task_sources
                validate_task_sources(c,self.repository,task)
                if task.execution.get('fallback_from'):
                    artifact.setdefault('metadata',{})['execution']={**task.execution,'validation':'service_recomputed'}
            self._save_run_in(c, record, artifact, media_type, raster=raster, assets=assets)
            task.run_id, task.artifact_id, task.error = record.id, record.artifact_id, record.error
            task.status = record.status
            if record.status == "succeeded" and record.artifact_id:
                self.repository.validate_frozen_task(task)
                project = self.repository._project(c, self.project_id)
                self.repository.attach_output(c,project,task,artifact,task.request.output_name or get_registration(task.request.tool_id).spec.name)
            if record.status == "succeeded" and record.artifact_id:
                try:
                    reg = get_registration(record.tool_id)
                    if reg is not None:
                        data = reg.model.model_validate(task.request.input)
                        cache_key = self.repository.compute_task_cache_key(reg, data, record.implementation_id, task.request.input)
                        self.repository._record_task_cache_in(c, self.project_id, cache_key, record.artifact_id, reg.spec.id, reg.spec.version)
                except Exception:
                    pass
            self.repository._save_task(c, task, task.publication_error or ("result saved" if task.status == "succeeded" else task.error))
