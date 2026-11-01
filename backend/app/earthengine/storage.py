"""Immutable project-owned cloud scene snapshots; never map layers by themselves."""
import json
from uuid import uuid4
from ..registry import ToolError
from ..workspace_store import canonical,now,version
from .models import SceneRef

def save(repo,project_id,records):
    result=[]
    with repo.store._connect() as c:
        c.execute('BEGIN IMMEDIATE');repo._project(c,project_id)
        for record in records:
            item={**record,'id':str(uuid4()),'created_at':now().isoformat()}
            item['version']=version(record)
            c.execute('INSERT INTO gis_gee_scenes VALUES (?,?,?)',(item['id'],project_id,canonical(item)))
            item['reference']=SceneRef(kind='gee-scene',id=item['id'],version=item['version']).model_dump(mode='json');result.append(item)
    return result

def list_scenes(repo,project_id):
    repo.get_project(project_id)
    with repo.store._connect() as c:
        result=[json.loads(row[0]) for row in c.execute('SELECT record FROM gis_gee_scenes WHERE project_id=? ORDER BY rowid DESC LIMIT 100',(project_id,))]
    for item in result:item['reference']={'kind':'gee-scene','id':item['id'],'version':item['version']}
    return result

def get(store,reference):
    while hasattr(store,'store'):store=store.store
    with store._connect() as c:row=c.execute('SELECT record FROM gis_gee_scenes WHERE id=?',(reference.id,)).fetchone()
    if row is None:raise ToolError('Earth Engine场景记录不存在，请在本工程重新检索。',404)
    record=json.loads(row[0])
    if record['version']!=reference.version:raise ToolError('Earth Engine场景快照版本不符，请刷新检索记录。',409)
    return record

def bindings(repo,project_id,ids):
    result={}
    with repo.store._connect() as c:
        for identifier in set(ids):
            row=c.execute('SELECT record FROM gis_gee_scenes WHERE project_id=? AND id=?',(project_id,identifier)).fetchone()
            if row:
                record=json.loads(row[0]);result[('gee-scene',identifier)]={'kind':'gee-scene','id':identifier,'version':record['version']}
    return result
