"""SQLite persistence; each operation owns its connection and transactions."""

import json
import os
import sqlite3
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from .schemas import DatasetDescriptor, RunRecord, WorkflowRecord, SourceRecord


class Store:
    def __init__(self, path: str | Path, *, recover_workflows=True):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            if str(self.path) != ':memory:':
                try:
                    connection.execute("PRAGMA journal_mode=WAL")
                    connection.execute("PRAGMA synchronous=NORMAL")
                except sqlite3.OperationalError:
                    pass
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS gis_extension_settings(id INTEGER PRIMARY KEY CHECK(id=1),revision INTEGER NOT NULL,disabled TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS file_uploads (id TEXT PRIMARY KEY, filename TEXT NOT NULL, size INTEGER NOT NULL, received INTEGER NOT NULL, created_at REAL NOT NULL, expected_sha256 TEXT, result TEXT);
                CREATE TABLE IF NOT EXISTS import_files(id TEXT PRIMARY KEY, original BLOB NOT NULL, projected BLOB);
                CREATE TABLE IF NOT EXISTS managed_rasters (id TEXT PRIMARY KEY, descriptor TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS raster_datasets (id TEXT PRIMARY KEY, descriptor TEXT NOT NULL, blob BLOB NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS plans (id TEXT PRIMARY KEY, record TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS resources (id TEXT PRIMARY KEY, record TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS artifact_assets (artifact_id TEXT NOT NULL REFERENCES artifacts(id), name TEXT NOT NULL, blob BLOB NOT NULL, media_type TEXT NOT NULL, PRIMARY KEY(artifact_id,name));
                CREATE TABLE IF NOT EXISTS datasets (
                    id TEXT PRIMARY KEY, descriptor TEXT NOT NULL,
                    geojson TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sources (
                    id TEXT PRIMARY KEY, record TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS artifacts (
                    id TEXT PRIMARY KEY, body TEXT NOT NULL, media_type TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, record TEXT NOT NULL, created_at TEXT NOT NULL,
                    artifact_id TEXT REFERENCES artifacts(id)
                );
                CREATE INDEX IF NOT EXISTS runs_created_at ON runs(created_at DESC);
                CREATE TABLE IF NOT EXISTS workflows (
                    id TEXT PRIMARY KEY, record TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS workflows_created_at ON workflows(created_at DESC);
            """)

            # Upgrade W1 stores without changing old IDs or records. Failed runs
            # have no artifact; a nullable FK preserves the atomic success path.
            columns = connection.execute("PRAGMA table_info(runs)").fetchall()
            if any(column[1] == "artifact_id" and column[3] for column in columns):
                connection.executescript("""
                    CREATE TABLE runs_nullable (
                        id TEXT PRIMARY KEY, record TEXT NOT NULL, created_at TEXT NOT NULL,
                        artifact_id TEXT REFERENCES artifacts(id)
                    );
                    INSERT INTO runs_nullable SELECT * FROM runs;
                    DROP TABLE runs;
                    ALTER TABLE runs_nullable RENAME TO runs;
                    CREATE INDEX runs_created_at ON runs(created_at DESC);
                """)
            if recover_workflows:
                rows = connection.execute("SELECT record FROM workflows").fetchall()
                for row in rows:
                    record = WorkflowRecord.model_validate_json(row[0])
                    if record.status != "running":
                        continue
                    record.status = "failed"
                    record.error = "workflow interrupted by server restart; automatic resume is not supported"
                    record.final_artifact_id = None
                    for step in record.nodes:
                        if step.status in ("running", "pending"):
                            step.status = "failed" if step.status == "running" else "skipped"
                            step.error = record.error
                    connection.execute("UPDATE workflows SET record = ? WHERE id = ?",
                                       (record.model_dump_json(), record.id))

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=15)
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 15000")
            with connection:
                yield connection
        finally:
            connection.close()

    def save_raster(self, descriptor, blob, *, original=None):
        with self._connect() as connection:
            connection.execute("INSERT INTO raster_datasets VALUES (?,?,?,?)",(descriptor.id,descriptor.model_dump_json(),blob,descriptor.created_at.isoformat()))
            if original is not None:
                connection.execute("INSERT INTO import_files VALUES (?,?,NULL)",(descriptor.id,original))

    def save_managed_raster(self, descriptor, staged_path, upload_id, result_json, *, keep_staged=False):
        import os
        root = self.path.parent / 'rasters'
        root.mkdir(exist_ok=True)
        if staged_path.resolve().parent != (self.path.parent / 'uploads').resolve():
            raise ValueError('invalid staged raster path')
        from uuid import UUID
        UUID(descriptor.id)
        target = root / (descriptor.id + '.tif')
        if target.exists():
            raise ValueError('managed raster already exists')
        # Hard-link within the same managed filesystem: staging remains recoverable
        # until the descriptor/session transaction commits, without a second copy.
        os.link(staged_path, target)
        os.utime(target, None)
        try:
            with self._connect() as connection:
                connection.execute('INSERT INTO managed_rasters VALUES (?,?,?)', (descriptor.id, descriptor.model_dump_json(), descriptor.created_at.isoformat()))
                connection.execute('UPDATE file_uploads SET result=? WHERE id=?', (result_json, upload_id))
        except Exception:
            target.unlink(missing_ok=True)
            raise
        if not keep_staged:
            staged_path.unlink(missing_ok=True)

    def get_raster(self, id):
        from .resource_models import RasterDescriptor
        with self._connect() as connection:
            row=connection.execute("SELECT descriptor,blob FROM raster_datasets WHERE id=?",(id,)).fetchone()
        if row:
            return RasterDescriptor.model_validate_json(row[0]), row[1]
        from .large_rasters import ManagedRasterFile
        with self._connect() as connection:
            managed = connection.execute('SELECT descriptor FROM managed_rasters WHERE id=?', (id,)).fetchone()
        if managed is None:
            return None
        descriptor = RasterDescriptor.model_validate_json(managed[0])
        from uuid import UUID
        UUID(descriptor.id)
        root = (self.path.parent / 'rasters').resolve()
        path = root / (descriptor.id + '.tif')
        if path.resolve().parent != root or not path.is_file():
            raise ValueError('managed raster file is unavailable')
        return descriptor, ManagedRasterFile(path, descriptor.byte_size, descriptor.crs)

    def list_rasters(self):
        from .resource_models import RasterDescriptor
        with self._connect() as connection:
            rows=connection.execute("SELECT descriptor,id,created_at FROM raster_datasets UNION ALL SELECT descriptor,id,created_at FROM managed_rasters ORDER BY created_at DESC,id LIMIT 100").fetchall()
        return [RasterDescriptor.model_validate_json(row[0]) for row in rows]

    def save_plan(self,record):
        with self._connect() as connection:
            connection.execute("INSERT INTO plans VALUES (?,?,?)",(record['id'],json.dumps(record,ensure_ascii=False,allow_nan=False),record['created_at']))

    def list_plans(self):
        with self._connect() as connection:
            rows=connection.execute("SELECT record FROM plans ORDER BY created_at DESC,id LIMIT 20").fetchall()
        return [json.loads(row[0]) for row in rows]

    def save_resources(self, records):
        with self._connect() as connection:
            for record in records:
                connection.execute("INSERT INTO resources VALUES (?,?,?)",(record['id'],json.dumps(record,ensure_ascii=False,allow_nan=False),record['created_at']))

    def list_resources(self):
        with self._connect() as connection:
            rows=connection.execute("SELECT record FROM resources ORDER BY created_at DESC,id LIMIT 100").fetchall()
        return [json.loads(row[0]) for row in rows]

    def get_asset(self, artifact_id, name):
        with self._connect() as connection:
            row=connection.execute("SELECT blob,media_type FROM artifact_assets WHERE artifact_id=? AND name=?",(artifact_id,name)).fetchone()
        return row if row else None

    def save_source(self, record: SourceRecord):
        with self._connect() as connection:
            connection.execute("INSERT INTO sources VALUES (?, ?, ?)",
                               (record.id, record.model_dump_json(), record.created_at.isoformat()))

    def list_sources(self) -> list[SourceRecord]:
        with self._connect() as connection:
            rows = connection.execute("SELECT record FROM sources ORDER BY created_at DESC, id").fetchall()
        return [SourceRecord.model_validate_json(row[0]) for row in rows]

    def get_source(self, source_id: str) -> SourceRecord | None:
        with self._connect() as connection:
            row = connection.execute("SELECT record FROM sources WHERE id = ?", (source_id,)).fetchone()
        return SourceRecord.model_validate_json(row[0]) if row else None

    def save_dataset(self, descriptor: DatasetDescriptor, geojson: dict, *, original=None, projected=None):
        with self._connect() as connection:
            self._save_dataset_in(connection, descriptor, geojson)
            if original is not None:
                connection.execute("INSERT INTO import_files VALUES (?,?,?)",(descriptor.id,original,projected))

    @staticmethod
    def _save_dataset_in(connection, descriptor, geojson):
        connection.execute(
            "INSERT INTO datasets VALUES (?, ?, ?, ?)",
            (descriptor.id, descriptor.model_dump_json(),
             json.dumps(geojson, ensure_ascii=False, allow_nan=False), descriptor.created_at.isoformat()),
        )

    def list_datasets(self) -> list[DatasetDescriptor]:
        with self._connect() as connection:
            rows = connection.execute("SELECT descriptor FROM datasets ORDER BY created_at DESC, id").fetchall()
        return [DatasetDescriptor.model_validate_json(row[0]) for row in rows]

    def get_dataset(self, dataset_id: str) -> tuple[DatasetDescriptor, dict] | None:
        with self._connect() as connection:
            row = connection.execute("SELECT descriptor, geojson FROM datasets WHERE id = ?", (dataset_id,)).fetchone()
        return (DatasetDescriptor.model_validate_json(row[0]), json.loads(row[1])) if row else None

    def save_run(self, record: RunRecord, artifact: dict | None, media_type: str, *, raster=None, assets=None):
        # Both records become visible together, including after a process restart.
        with self._connect() as connection:
            self._save_run_in(connection, record, artifact, media_type, raster=raster, assets=assets)

    def _save_run_in(self, connection, record, artifact, media_type, *, raster=None, assets=None):
        # Narrow transaction hook: callers may atomically associate GIS task state.
        if raster is not None:
            descriptor, blob = raster
            from .windowed_rasters import OutputFile
            if isinstance(blob, OutputFile):
                if blob.path != self.path.parent/'rasters'/(descriptor.id+'.tif') or blob.path.stat().st_size != descriptor.byte_size:
                    raise ValueError('invalid managed raster result')
                connection.execute('INSERT INTO managed_rasters VALUES (?,?,?)',
                                   (descriptor.id,descriptor.model_dump_json(),descriptor.created_at.isoformat()))
            else:
                connection.execute("INSERT INTO raster_datasets VALUES (?,?,?,?)",(descriptor.id,descriptor.model_dump_json(),blob,descriptor.created_at.isoformat()))
        if artifact is not None:
            connection.execute("INSERT INTO artifacts VALUES (?, ?, ?)",
                               (record.artifact_id, json.dumps(artifact, ensure_ascii=False, allow_nan=False), media_type))
        for name,(blob,asset_media) in (assets or {}).items():
            connection.execute("INSERT INTO artifact_assets VALUES (?,?,?,?)",(record.artifact_id,name,blob,asset_media))
        connection.execute("INSERT INTO runs VALUES (?, ?, ?, ?)",
                           (record.id, record.model_dump_json(), record.created_at.isoformat(), record.artifact_id))

    def get_run(self, run_id: str) -> RunRecord | None:
        with self._connect() as connection:
            row = connection.execute("SELECT record FROM runs WHERE id = ?", (run_id,)).fetchone()
        return RunRecord.model_validate_json(row[0]) if row else None

    def list_runs(self) -> list[RunRecord]:
        with self._connect() as connection:
            rows = connection.execute("SELECT record FROM runs ORDER BY created_at DESC, id LIMIT 50").fetchall()
        return [RunRecord.model_validate_json(row[0]) for row in rows]

    def get_artifact(self, artifact_id: str) -> tuple[dict, str] | None:
        with self._connect() as connection:
            row = connection.execute("SELECT body, media_type FROM artifacts WHERE id = ?", (artifact_id,)).fetchone()
        return (json.loads(row[0]), row[1]) if row else None

    def save_workflow(self, record: WorkflowRecord):
        with self._connect() as connection:
            connection.execute("INSERT INTO workflows VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET record=excluded.record",
                               (record.id, record.model_dump_json(), record.created_at.isoformat()))

    def get_workflow(self, workflow_id: str) -> WorkflowRecord | None:
        with self._connect() as connection:
            row = connection.execute("SELECT record FROM workflows WHERE id = ?", (workflow_id,)).fetchone()
        return WorkflowRecord.model_validate_json(row[0]) if row else None

    def list_workflows(self) -> list[WorkflowRecord]:
        with self._connect() as connection:
            rows = connection.execute("SELECT record FROM workflows ORDER BY created_at DESC, id LIMIT 20").fetchall()
        return [WorkflowRecord.model_validate_json(row[0]) for row in rows]


@lru_cache(maxsize=1)
def get_store() -> Store:
    default_dir = Path(__file__).resolve().parents[2] / ".state"
    state_dir = Path(os.environ.get("GEOSPACE_STATE_DIR", str(default_dir)))
    return Store(state_dir / "geospace.sqlite3")
