"""Actual DSH API + PostGIS snapshot + GIS chain, synthetic test database only.

This performs HTTP API checks. It does not retrieve the browser UI, control a
browser, invoke a main model or claim visual/interaction acceptance.
"""
import argparse,base64,json,re,time,uuid
from pathlib import Path
import httpx


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--connection-file',required=True)
    parser.add_argument('--schema',required=True)
    parser.add_argument('--dsh-log',default='.state/dsh-server.log')
    parser.add_argument('--output',default='.state/c1-api-evidence/dsh-postgis-proof.json')
    args=parser.parse_args()
    config=json.loads(Path(args.connection_file).read_text())
    if not config['dbname'].startswith('geospace_test') or not re.fullmatch('gis_acceptance_[a-z0-9]+',args.schema):parser.error('probe requires an explicitly supplied isolated synthetic database')
    log=Path(args.dsh_log).read_text();clean=re.sub(chr(27)+re.escape('[')+'[0-9;]*m','',log)
    login=re.search('http://127[.]0[.]0[.]1:3088/[^'+chr(10)+' ]+',clean).group(0)
    endpoint='http://127.0.0.1:3088/api/geospace/request'
    proof={'synthetic':True,'plugin_version':'0.1.10','tasks':[],'main_model_invoked':False,'browser_ui_verified':False}
    with httpx.Client(timeout=60,trust_env=False,follow_redirects=False) as client:
        proof['anonymous_status']=client.post(endpoint,json={'method':'GET','path':'/health'}).status_code
        assert proof['anonymous_status']==401
        assert client.get(login).status_code==303
        def reply(method,path,body=None):
            payload={'method':method,'path':path}
            if body is not None:payload['body']=body
            response=client.post(endpoint,json=payload)
            assert response.status_code==200,(path,response.status_code)
            return response.json()
        def api(method,path,body=None):
            result=reply(method,path,body)
            assert result['status']<400,(path,result['data'].get('detail'))
            return result if result.get('encoding')=='base64' else result['data']
        project=api('POST','/v1/projects',{'name':'PostGIS筛选与缓冲制图验算（合成数据）'});pid=project['id'];proof['project_id']=pid
        proof['logical_tools']=len(api('GET','/v1/tools')['tools']);proof['modules']=len(api('GET','/v1/modules')['modules'])
        assert proof['logical_tools']==29 and proof['modules']==9
        connection=api('POST','/v1/projects/'+pid+'/connections',config);cid=connection['id'];proof['connection_id']=cid
        assert 'password' not in connection and config['password'] not in json.dumps(connection)
        context=api('GET','/v1/projects/'+pid+'/context')
        assert len(context['connections'])==1 and context['connections'][0]['connected']
        assert config['password'] not in json.dumps(context)
        tables=api('GET','/v1/projects/'+pid+'/connections/'+cid+'/tables')['tables']
        assert any(t['schema_name']==args.schema and t['table_name']=='facilities' for t in tables)
        info=api('POST','/v1/projects/'+pid+'/connections/'+cid+'/table-info',{'schema_name':args.schema,'table':'facilities'})['table']
        assert info['row_count']==3 and info['srid']==3857 and info['primary_keys']==['id']
        proof['table_info']={key:info[key] for key in ('row_count','srid','bounds','primary_keys')}
        other=api('POST','/v1/projects',{'name':'数据库引用隔离验算（合成）'})
        invalid=reply('POST','/v1/projects/'+other['id']+'/tasks',{'request_key':str(uuid.uuid4()),'tool_id':'db.status','input':{'connection':{'kind':'connection','id':cid}}})
        assert invalid['status']==422;proof['cross_project_status']=invalid['status']
        def run(tool,input,name):
            body={'request_key':str(uuid.uuid4()),'tool_id':tool,'input':input,'output_name':name}
            accepted=api('POST','/v1/projects/'+pid+'/tasks',body)
            retry=api('POST','/v1/projects/'+pid+'/tasks',body);assert retry['id']==accepted['id']
            deadline=time.monotonic()+60
            while time.monotonic()<deadline:
                task=api('GET','/v1/projects/'+pid+'/tasks/'+accepted['id'])
                if task['status'] not in ('queued','running','cancelling'):break
                time.sleep(.2)
            assert task['status']=='succeeded',(tool,task.get('error'))
            artifact=api('GET','/v1/artifacts/'+task['artifact_id'])
            assert config['password'] not in json.dumps(artifact)
            proof['tasks'].append({'tool_id':tool,'task_id':task['id'],'artifact_id':task['artifact_id'],'implementation_id':artifact['metadata']['implementation_id'],'output_layer_id':task.get('output_layer_id'),'sources':artifact['metadata']['sources']})
            return task,artifact
        ref={'kind':'connection','id':cid}
        run('db.status',{'connection':ref},'数据库状态')
        run('db.tables',{'connection':ref},'数据库空间表')
        run('db.table_info',{'connection':ref,'schema_name':args.schema,'table':'facilities'},'学校表信息')
        _,query=run('db.query',{'connection':ref,'sql':'SELECT COUNT(*) AS count FROM '+args.schema+".facilities WHERE kind = 'school'"},'学校数量统计')
        assert query['rows']==[{'count':2}];proof['school_count']=2
        export,layer=run('db.export',{'connection':ref,'schema_name':args.schema,'table':'facilities','where':"kind = 'school'"},'数据库合成学校')
        assert len(layer['features'])==2 and layer['metadata']['source_crs']=='EPSG:3857'
        assert layer['features'][0]['geometry']['coordinates']==[114.17,22.32]
        buffer,area=run('vector.buffer',{'source':{'kind':'artifact','id':export['artifact_id']},'distance':1,'unit':'km','dissolve':False},'学校1千米缓冲区')
        assert len(area['features'])==2
        layout,map_result=run('map.thematic',{'source':{'kind':'artifact','id':buffer['artifact_id']},'title':'Synthetic schools - 1 km buffers','fmt':'png','source_label':'Synthetic PostGIS acceptance fixture'},'数据库学校缓冲区地图')
        image=api('GET',map_result['download_url']);blob=base64.b64decode(image['data'])
        assert image['media_type']=='image/png' and blob.startswith(bytes([137,80,78,71]))
        png=Path(args.output).with_suffix('.png');png.write_bytes(blob)
        proof['map_png_bytes']=len(blob);proof['layers']=len(api('GET','/v1/projects/'+pid)['layers']);assert proof['layers']==2
        disconnected=api('POST','/v1/projects/'+pid+'/connections/'+cid+'/disconnect');assert not disconnected['connected']
        resumed=api('POST','/v1/projects/'+pid+'/connections/'+cid+'/reconnect',config);assert resumed['id']==cid and resumed['connected']
        proof['reconnection_preserved_id']=True
    Path(args.output).write_text(json.dumps(proof,ensure_ascii=False,indent=2)+chr(10))
    print(json.dumps({'tasks':len(proof['tasks']),'layers':proof['layers'],'school_count':2,'anonymous':401,'cross_project':422,'png_bytes':proof['map_png_bytes'],'reconnection_preserved_id':True},ensure_ascii=False))


if __name__=='__main__':main()
