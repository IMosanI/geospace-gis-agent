"""SQLite persistence; each operation owns its connection and transactions."""

import json
import os
import sqlite3
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from .schemas import DatasetDescriptor, RunRecord, WorkflowRecord, SourceRecord


class Store:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript("""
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
            with connection:
                yield connection
        finally:
            connection.close()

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

    def save_dataset(self, descriptor: DatasetDescriptor, geojson: dict):
        with self._connect() as connection:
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

    def save_run(self, record: RunRecord, artifact: dict | None, media_type: str):
        # Both records become visible together, including after a process restart.
        with self._connect() as connection:
            if artifact is not None:
                connection.execute("INSERT INTO artifacts VALUES (?, ?, ?)",
                                   (record.artifact_id, json.dumps(artifact, ensure_ascii=False, allow_nan=False), media_type))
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
