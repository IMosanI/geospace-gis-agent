"""GIS metadata persistence and atomic task/artifact publication."""

import hashlib
import json
from datetime import datetime, timezone
from uuid import uuid4

from .data import describe_collection
from .registry import ToolError, get_registration
from .schemas import DataRef
from .store import Store
from .workspace_models import LayerRecord, ProjectRecord, ResourceRef, TaskEvent, TaskRecord
from .layer_styles import next_vector_style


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
        with store._connect() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS gis_connections(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,record TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS gis_project_sources(project_id TEXT NOT NULL,source_id TEXT NOT NULL,PRIMARY KEY(project_id,source_id));
                CREATE TABLE IF NOT EXISTS gis_project_stac(project_id TEXT NOT NULL,record_id TEXT NOT NULL,PRIMARY KEY(project_id,record_id));
                CREATE TABLE IF NOT EXISTS gis_wms_connections(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,record TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS gis_gee_scenes(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,record TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS gis_wms_resources(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,connection_id TEXT NOT NULL,record TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS gis_source_imports(project_id TEXT NOT NULL,request_key TEXT NOT NULL,request_hash TEXT NOT NULL,receipt TEXT NOT NULL,PRIMARY KEY(project_id,request_key));
                CREATE TABLE IF NOT EXISTS gis_projects (id TEXT PRIMARY KEY, record TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS gis_package_imports(request_key TEXT PRIMARY KEY,fingerprint TEXT NOT NULL,receipt TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS gis_tasks (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES gis_projects(id),
                    request_key TEXT NOT NULL, request_hash TEXT NOT NULL,
                    status TEXT NOT NULL, record TEXT NOT NULL,
                    lease_token TEXT, lease_until REAL, UNIQUE(project_id,request_key)
                );
                CREATE TABLE IF NOT EXISTS gis_drawings (
                    project_id TEXT NOT NULL REFERENCES gis_projects(id), request_key TEXT NOT NULL,
                    request_hash TEXT NOT NULL, receipt TEXT NOT NULL, PRIMARY KEY(project_id,request_key)
                );
                CREATE TABLE IF NOT EXISTS gis_browser_receipts(task_id TEXT PRIMARY KEY REFERENCES gis_tasks(id),lease_token TEXT NOT NULL,fingerprint TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS gis_tasks_queue ON gis_tasks(status,project_id);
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

    def _save_project(self, c, project):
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

    def get_project(self, project_id):
        with self.store._connect() as c:
            return self._project(c, project_id)

    def resource_info(self, ref, *, metadata_only=False):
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
        info = self.resource_info(request.resource)
        self.validate_layer_style(request.resource, request.style)
        layer = LayerRecord(**request.model_dump(), id=str(uuid4()), project_id=project_id, created_at=now())
        with self.store._connect() as c:
            c.execute("BEGIN IMMEDIATE")
            project = self._project(c, project_id)
            if len(project.layers) >= 100:
                raise ToolError("project supports at most 100 layers", 413)
            if info['kind'] == 'vector' and 'style' not in request.model_fields_set:
                layer.style = next_vector_style(project.layers)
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
            if project.revision != request.revision:
                raise ToolError("project changed; reload before editing", 409)
            if request.name is not None:
                project.name = request.name
            if request.view is not None:
                project.view = request.view
            if request.layer_order is not None:
                by_id = {l.id: l for l in project.layers}
                if len(request.layer_order) != len(by_id) or set(request.layer_order) != set(by_id):
                    raise ToolError("layer_order must be an exact permutation")
                project.layers = [by_id[i] for i in request.layer_order]
            self._save_project(c, project)
        return project

    def update_layer(self, project_id, layer_id, request=None, *, revision=None, delete=False):
        with self.store._connect() as c:
            c.execute("BEGIN IMMEDIATE")
            project = self._project(c, project_id)
            if project.revision != (revision if delete else request.revision):
                raise ToolError("project changed; reload before editing", 409)
            layer = next((l for l in project.layers if l.id == layer_id), None)
            if layer is None:
                raise ToolError("layer not found in project", 404)
            if delete:
                project.layers = [l for l in project.layers if l.id != layer_id]
            else:
                patch = request.model_dump(exclude_none=True, exclude={"revision"})
                layer = LayerRecord.model_validate({**layer.model_dump(), **patch})
                self.validate_layer_style(layer.resource, layer.style)
                project.layers = [layer if l.id == layer_id else l for l in project.layers]
            self._save_project(c, project)
        return project

    def project_context(self, project_id):
        project = self.get_project(project_id)
        result = project.model_dump(mode="json")
        from .layer_resources import availability
        from .project_references import layer_reference_version
        for layer, record in zip(result["layers"], project.layers):
            status = availability(self, record)
            layer.update(availability=status['status'], kind=status['kind'])
            layer['reference_version'] = layer_reference_version(record)
            if status['status'] == 'ready':
                info = self.resource_info(record.resource, metadata_only=True)
                layer['descriptor'] = info['descriptor']
            else:
                layer['source_error'] = status['reason']
        from .database.storage import list_connections
        from .database.manager import manager_for
        from .earthengine.storage import list_scenes
        result["earthengine_scenes"]=list_scenes(self,project_id)
        result["connections"]=[{**item,"connected":manager_for(self.store).connected(item["id"])} for item in list_connections(self.store,project_id)]
        return result

    def layer_content(self, project_id, layer_id):
        project = self.get_project(project_id)
        layer = next((l for l in project.layers if l.id == layer_id), None)
        if layer is None:
            raise ToolError("layer not found in project", 404)
        info = self.resource_info(layer.resource)
        if info['kind'] == 'wms':
            from .wms import get_wms_resource, get_connection
            descriptor = get_wms_resource(self, layer.resource.id, project_id)
            return {'kind': 'wms', 'descriptor': descriptor.model_dump(mode='json'),
                    'bounds': descriptor.bounds, 'display_only': True,
                    'connection_revision':get_connection(self,project_id,descriptor.connection_id).revision}
        if info["kind"] == "raster":
            descriptor = info["descriptor"]
            rid = descriptor["id"]
            preview = info.get("preview", {"url": f"/v1/rasters/{rid}/preview.png", "bounds": descriptor["bounds"]})
            display = layer.style.raster
            if display is not None:
                preview = {"url": f"/v1/projects/{project_id}/layers/{layer_id}/preview.png", "bounds": descriptor["bounds"]}
            return {"kind": "raster", "descriptor": descriptor, "preview_url": preview["url"], "bounds": preview["bounds"],
                    "preview_raster_style": display.model_dump(mode="json") if display else None,
                    "preview_style_version": raster_preview_version(layer) if display else None,
                    "download_url": "/v1/rasters/" + rid + "/download.tif"}
        if layer.resource.kind == "dataset":
            body = self.store.get_dataset(layer.resource.id)[1]
        else:
            body = self.store.get_artifact(layer.resource.id)[0]
        if body["type"] == "Feature":
            body = {"type": "FeatureCollection", "features": [body]}
        return {"kind": "vector", "descriptor": info["descriptor"], "geojson": body}

    def layer_preview(self, project_id, layer_id, legend=None, expected_style=None):
        project = self.get_project(project_id)
        layer = next((value for value in project.layers if value.id == layer_id), None)
        if layer is None:
            raise ToolError("layer not found in project", 404)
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

    def create_task(self, project_id, request):
        with self.store._connect() as c:
            c.execute("BEGIN IMMEDIATE")
            return self._create_task_in(c, project_id, request)

    def _create_task_in(self, c, project_id, request, *, model_run_id=None, model_artifacts=()):
        canonical_request = request.model_dump(mode="json", exclude={"request_key"})
        # Preserve pre-implementation retry hashes across service upgrades.
        if canonical_request.get("implementation_id") in (None, "python"):
            canonical_request.pop("implementation_id", None)
        request_hash = version(canonical_request)
        project = self._project(c, project_id)
        existing = c.execute("SELECT request_hash,record FROM gis_tasks WHERE project_id=? AND request_key=?", (project_id, request.request_key)).fetchone()
        if existing:
            if existing[0] != request_hash:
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
        execution = freeze_execution(self, c, project, request, data, registration, model_artifacts=model_artifacts)
        if execution is None:
            choose(request.tool_id, request.implementation_id, registration.handler, data)
        # Layer/resource membership is explicit, never inferred from another project.
        allowed = {(l.resource.kind, l.resource.id) for l in project.layers}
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
        if request.tool_id=='python.run':
            if model_run_id is not None:raise ToolError('Python scripts require a dedicated reviewed task',409)
            from .python_gis import freeze
            execution=freeze(self,c,project,request,data)
        task = TaskRecord(id=str(uuid4()), project_id=project_id, request=request, status="queued", created_at=now(), updated_at=now(), model_run_id=model_run_id, publish_layer=model_run_id is None, execution=execution)
        c.execute("INSERT INTO gis_tasks(id,project_id,request_key,request_hash,status,record) VALUES (?,?,?,?,?,?)", (task.id, project_id, request.request_key, request_hash, task.status, task.model_dump_json()))
        self._save_task(c, task, "accepted")
        return task

    def get_task(self, project_id, task_id):
        with self.store._connect() as c:
            return self._task(c, project_id, task_id)

    def list_tasks(self, project_id):
        with self.store._connect() as c:
            self._project(c, project_id)
            rows = c.execute("SELECT record FROM gis_tasks WHERE project_id=? ORDER BY rowid DESC LIMIT 100", (project_id,)).fetchall()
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
            if task.publish_layer and record.status == "succeeded" and artifact.get("type") in ("Feature", "FeatureCollection", "RasterResult"):
                project = self.repository._project(c, self.project_id)
                if len(project.layers) >= 100:
                    raise ToolError("project supports at most 100 layers", 413)
                layer = LayerRecord(id=str(uuid4()), project_id=project.id,
                    name=task.request.output_name or get_registration(task.request.tool_id).spec.name,
                    resource=ResourceRef(kind="artifact", id=record.artifact_id, version=version(artifact)), created_at=now())
                if artifact.get('type') in ('Feature', 'FeatureCollection'):
                    layer.style = next_vector_style(project.layers)
                project.layers.insert(0, layer)
                task.output_layer_id = layer.id
                self.repository._save_project(c, project)
            self.repository._save_task(c, task, "result published" if task.status == "succeeded" else task.error)
