"""Only public connection metadata is persisted; no DSN/password/config blobs."""
import json
from ..registry import ToolError

def initialize(store):
    with store._connect() as connection:
        connection.execute('CREATE TABLE IF NOT EXISTS gis_connections(id TEXT PRIMARY KEY, project_id TEXT NOT NULL, record TEXT NOT NULL)')

def put(store,record,*,replace=False):
    initialize(store)
    with store._connect() as connection:
        connection.execute('BEGIN IMMEDIATE')
        if replace:
            existing=connection.execute('SELECT project_id FROM gis_connections WHERE id=?',(record['id'],)).fetchone()
            if existing is None or existing[0]!=record['project_id']:raise ToolError('connection not found in project',404)
            connection.execute('UPDATE gis_connections SET record=? WHERE id=?',(json.dumps(record,ensure_ascii=False,allow_nan=False),record['id']))
        else:
            count=connection.execute('SELECT COUNT(*) FROM gis_connections WHERE project_id=?',(record['project_id'],)).fetchone()[0]
            if count>=16:raise ToolError('project supports at most 16 database connections',413)
            connection.execute('INSERT INTO gis_connections VALUES (?,?,?)',(record['id'],record['project_id'],json.dumps(record,ensure_ascii=False,allow_nan=False)))

def get(store,id,project_id=None):
    initialize(store)
    with store._connect() as connection:row=connection.execute('SELECT record FROM gis_connections WHERE id=?',(id,)).fetchone()
    if row is None:raise ToolError('connection not found',404)
    record=json.loads(row[0])
    if project_id is not None and record['project_id']!=project_id:raise ToolError('connection must belong to this project',422)
    return record

def list_connections(store,project_id):
    initialize(store)
    with store._connect() as connection:rows=connection.execute('SELECT record FROM gis_connections WHERE project_id=? ORDER BY rowid',(project_id,)).fetchall()
    return [json.loads(row[0]) for row in rows]
