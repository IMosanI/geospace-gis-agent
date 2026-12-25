import test from 'node:test';
import assert from 'node:assert/strict';
import {receiptTask,normalizedCard,reportSample,deepLink,readTaskLink,hasReport} from '../src/workbench/assistantPresentation.mjs';

const task={id:'t',project_id:'p',status:'succeeded',request:{tool_id:'vector.summary'}};
const message=(name,reply)=>({role:'tool',status:'done',name,result:JSON.stringify(reply)});
test('only a known successful tool call with its own exact single TaskRecord can bind a card',()=>{
  for(const [name,body] of [['gis_run',task],['gis_task',task],['gis_result',{task}],['gis_run',{task,review_required:true}]]){
    assert.deepEqual(receiptTask(message(name,body),'p'),{taskId:'t',projectId:'p',status:'succeeded'});
  }
  for(const m of [message('gis_task',{tasks:[task]}),message('gis_run',{dry_run:true}),message('gis_context',task),{...message('gis_run',task),role:'assistant'},
      {...message('gis_run',task),status:'failed'},message('gis_result',{task:{...task,project_id:'other'}}),message('gis_result',{task:{...task,id:'../t'}})]){
    assert.equal(receiptTask(m,'p'),null);
  }
});
test('only completed owned artifacts and still-bound layers get actionable affordances',()=>{
  const raw={task_id:'t',status:'succeeded',kind:'map',artifact_id:'a',resource:{kind:'artifact',id:'a',version:'v'},output_layer_id:'l',
    preview_path:'/v1/projects/p/assistant-results/t/preview.png',metrics:[{label:'目标像元',value:0},{label:'bad',value:NaN},{label:'面积',value:4.2,unit:'km²'}]};
  const c=normalizedCard(raw,'p');assert.equal(c.layerId,'l');assert.equal(c.metrics.length,2);assert.equal(c.previewPath,raw.preview_path);
  assert.equal(normalizedCard({...raw,preview_path:'https://third.example/image'},'p').previewPath,null);
  assert.equal(normalizedCard(raw,'other').previewPath,null);
  assert.equal(normalizedCard({...raw,resource:{...raw.resource,id:'rebound'}},'p').layerId,null);
  for(const status of ['queued','running','failed','cancelled']){const x=normalizedCard({...raw,status},'p');assert.equal(x.kind,'task');assert.equal(x.artifactId,null);assert.equal(x.previewPath,null);assert.deepEqual(x.metrics,[]);}
  assert.equal(hasReport({...c,kind:'raster',toolId:'raster.otsu'}),true);
});
test('tabular preview caps dimensions, preserves zero and null, never plots mixed KPI units',()=>{
 const table={columns:['group','count','sum','extra','min','max'],rows:Array.from({length:12},(_,i)=>({group:'G'+i,count:i,sum:0,extra:{private:'x'}})),total_rows:220,total_columns:12};
 const r=reportSample(table);assert.equal(r.rows.length,5);assert.equal(r.columns.length,5);assert.equal(r.total,220);assert.equal(r.columnCount,12);assert.equal(r.points[0].value,0);assert.equal(r.rows[0].extra,null);
 assert.deepEqual(reportSample({columns:['metric','value'],rows:[{metric:'面积',value:3},{metric:'像元',value:20}]}).points,[]);
 assert.equal(reportSample({features:[]}),null);
});
test('task deep links support aliases but reject missing, conflicting or invalid scope',()=>{
 const u=deepLink('exact-p','exact-t','map');assert.deepEqual(readTaskLink(u.slice(1)),{projectId:'exact-p',taskId:'exact-t',action:'map'});
 assert.deepEqual(readTaskLink('?workspace=tasks&project_id=p&task=t'),{projectId:'p',taskId:'t',action:'task'});
 assert.equal(readTaskLink('?project_id=p'),null);
 for(const q of ['?task=t','?task=t&project=a&project_id=b','?task=a&task=b&project=p','?project=p&task=../t','?project=p&task=t&result=execute'])assert.ok(readTaskLink(q).error);
});

test('map reveal revalidates output resource/version at the final read before changing visibility/order',async()=>{
  const {revealResult}=await import('../src/workbench/resultPresentation.mjs');const calls=[];
  const api=async(method,path)=>{calls.push([method,path]);return {layers:[{id:'l',resource:{kind:'artifact',id:'replacement',version:'new'}}]};};
  await assert.rejects(revealResult(api,'p','l',()=>true,{id:'a',version:'old'}),/已变更/);
  assert.deepEqual(calls,[['GET','/v1/projects/p']]);
});

test('non-tabular reports open their actual artifact, while a compact table is offered only for known safe previews',async()=>{
  const {canSampleReport}=await import('../src/workbench/assistantPresentation.mjs');
  const sample={kind:'report',artifactId:'a',toolId:'data.describe'};
  assert.equal(hasReport(sample),true);assert.equal(canSampleReport(sample),false);
  assert.equal(canSampleReport({...sample,toolId:'db.query'}),false);
  assert.equal(canSampleReport({...sample,kind:'raster',toolId:'raster.otsu'}),true);
  assert.equal(canSampleReport({...sample,kind:'vector',toolId:'raster.governance_grid'}),true);
});
