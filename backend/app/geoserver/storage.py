import json
from ..registry import ToolError


def initialize(store):
    with store._connect() as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS gis_geoserver_connections(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,record TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS gis_geoserver_operations(project_id TEXT NOT NULL,request_key TEXT NOT NULL,fingerprint TEXT NOT NULL,record TEXT NOT NULL,PRIMARY KEY(project_id,request_key));''')


def get(store,id,project_id):
    initialize(store)
    with store._connect() as c:r=c.execute('SELECT record FROM gis_geoserver_connections WHERE id=? AND project_id=?',(id,project_id)).fetchone()
    if not r:raise ToolError('GeoServer连接不属于当前工程',404)
    return json.loads(r[0])


def connections(store,project_id):
    initialize(store)
    with store._connect() as c:return [json.loads(r[0]) for r in c.execute('SELECT record FROM gis_geoserver_connections WHERE project_id=? ORDER BY rowid',(project_id,))]


def save_connection(store,record,replace=False):
    initialize(store)
    with store._connect() as c:
        c.execute('BEGIN IMMEDIATE')
        if replace:
            c.execute('UPDATE gis_geoserver_connections SET record=? WHERE id=? AND project_id=?',(json.dumps(record),record['id'],record['project_id']))
        else:
            if c.execute('SELECT COUNT(*) FROM gis_geoserver_connections WHERE project_id=?',(record['project_id'],)).fetchone()[0]>=16:raise ToolError('每个工程最多16个GeoServer连接',413)
            c.execute('INSERT INTO gis_geoserver_connections VALUES (?,?,?)',(record['id'],record['project_id'],json.dumps(record)))


def operation(store,project_id,key,fingerprint):
    initialize(store)
    with store._connect() as c:r=c.execute('SELECT fingerprint,record FROM gis_geoserver_operations WHERE project_id=? AND request_key=?',(project_id,key)).fetchone()
    if not r:return None
    if r[0]!=fingerprint:raise ToolError('同一发布重试标识不能用于不同操作',409)
    return json.loads(r[1])


def save_operation(store,project_id,key,fingerprint,record):
    with store._connect() as c:
        c.execute('INSERT INTO gis_geoserver_operations VALUES (?,?,?,?) ON CONFLICT(project_id,request_key) DO UPDATE SET record=excluded.record',(project_id,key,fingerprint,json.dumps(record,ensure_ascii=False)))
