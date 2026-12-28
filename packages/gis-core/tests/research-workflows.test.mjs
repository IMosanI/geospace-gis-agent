import test from 'node:test';
import assert from 'node:assert/strict';
import {fromArrayBuffer} from 'geotiff';
import {canReplay,replayValues,recipes} from '../src/workbench/taskReplay.mjs';
import {tutorialImage,runTutorial,tutorialResultLayer} from '../src/workbench/tutorials.mjs';
import {otsuBrief} from '../src/workbench/offlineBrief.mjs';
import {projectPackageRoute} from '../src/project-package-route.mjs';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';
import {readFileSync} from 'node:fs';

const tools=JSON.parse(readFileSync(new URL('./fixtures/registered-tools.json',import.meta.url))).tools;
const tool=tools.find(t=>t.id==='raster.otsu');
const source={kind:'raster',id:'r-1'};
const layer={id:'a',name:'指数',resource:{...source,version:'v1'}};
const input={source,band:1,bins:256,direction:'above'};
const task={id:'origin',status:'failed',source_snapshot:layer.resource,tool_version:tool.version,
  request:{tool_id:tool.id,input,output_name:'old',request_key:'private-key',prompt:'private-prompt',publish_layer:true}};

test('version and resource changes require explicit rebinding even with a matching name',()=>{
  assert.ok(canReplay(task));
  assert.equal(canReplay({...task,status:'running'}),false);
  assert.equal(canReplay({...task,request:{...task.request,tool_id:'python.run'}}),false);
  assert.deepEqual(replayValues(task,tool,[layer]).input,input);
  for(const altered of [{...task,source_snapshot:null},{...task,tool_version:'old'}]){
    assert.equal(replayValues(altered,tool,[layer]).input.source,undefined);
  }
  for(const change of [{id:'other'},{version:'other'}]){
    const modified={...layer,resource:{...layer.resource,...change}};
    assert.equal(replayValues(task,tool,[modified]).input.source,undefined);
  }
  const copy=recipes('p',tool.id,input,false);
  assert.deepEqual(JSON.parse(copy.MCP).arguments.input,input);
  assert.match(copy.CLI,/--no-publish/);
  assert.doesNotMatch(JSON.stringify(copy),/private-|request_key|prompt/);
  for(const bad of [{...input,token:'secret'},{...input,source:{kind:'raster',id:'../../x'}},{...input,direction:"' ; echo"}]){
    assert.equal(recipes('p',tool.id,bad,true),null);
  }
});

test('failed task reopens with original bins and sends a new request without modifying history',async t=>{
  const Dialog=await compileComponent(new URL('../src/workbench/ToolDialog.tsx',import.meta.url),'ToolDialog');
  const v=await domHarness();t.after(()=>v.cleanup());
  const calls=[];
  globalThis.fetch=async(_,options)=>{
    const req=JSON.parse(options.body);calls.push(req);
    return {ok:true,json:async()=>({status:200,data:req.method==='GET'?{implementations:[]}:{id:'new',request:req.body}})};
  };
  await v.render(React.createElement(Dialog,{tool,replay:task,project:{id:'p',layers:[layer]},offset:0,
    contents:{a:{kind:'raster',descriptor:{count:1}}},onAccepted(){},onClose(){}}));
  const bins=v.container.querySelectorAll('input[type=number]')[1];
  assert.equal(bins.value,'256');
  await v.setInput(bins,'128');
  await v.click(v.container.querySelector('footer button.gs-primary'));
  const sent=calls.find(c=>c.method==='POST').body;
  assert.equal(sent.input.bins,128);
  assert.equal(task.request.input.bins,256);
  assert.notEqual(sent.request_key,task.request.request_key);
  assert.deepEqual(sent.input.source,source);
  assert.equal(sent.prompt,undefined);
});

test('tutorial grid and both prebound task chains are deterministic',async()=>{
  const bytes=tutorialImage(), img=await (await fromArrayBuffer(bytes.buffer)).getImage();
  const [green,swir]=await img.readRasters();
  assert.equal(green.length,7680);
  assert.equal(green.filter((n,i)=>n>swir[i]).length,2293);
  for(const kind of ['water','buffer']){
    const log=[];
    await runTutorial(kind,'p',async(method,path,body)=>{
      log.push({method,path,body});
      return {id:'d',version:'v',resource:source,status:'succeeded'};
    });
    assert.equal(log.length,3);assert.equal(log[2].body.use_cache,false);
    const steps=log[2].body.steps;
    if(kind==='water'){
      assert.equal(steps[0].input.index,'MNDWI');assert.deepEqual(steps[1].input.source,{step:'index'});
    }else{
      assert.equal(log[0].body.geojson.features.length,6);
      assert.equal(steps[0].input.distance,100);assert.equal(steps[0].input.dissolve,false);
    }
  }
});

test('offline mask brief contains only the embedded image, escapes text and labels unknown dates',()=>{
  const artifact={raster:{role:'mask',crs:'EPSG:32650',width:32,height:32},
    metadata:{operation:'otsu',direction:'above',otsu_threshold:.121,selected_count:2,valid_count:8,area_km2:null}};
  const png='iVBORw0KGgo=';
  const html=otsuBrief(artifact,task,png,'<script>alert(1)</script>');
  assert.match(html,/25%/);assert.match(html,/未计算/);assert.match(html,/未提供/);
  assert.match(html,/data:image\/png;base64,/);assert.doesNotMatch(html,/<script|https?:|private-/);
  assert.throws(()=>otsuBrief(artifact,task,'data:image/svg+xml,x'));
});

test('research download accepts task identity only for the research format',async()=>{
  const route=projectPackageRoute({origin:'http://invalid.invalid',prepare:()=>{throw new Error('unexpected transport')}});
  for(const query of ['format=research','format=research&task_id=a&task_id=b','format=research&task_id=../a','format=qgis&task_id=a']){
    const response=await route.fetch(new Request('http://local/api/geospace/project-package?project_id=p&'+query));
    assert.equal(response.status,400);assert.doesNotMatch(await response.text(),/unexpected transport/);
  }
});

test('Otsu uses the explicitly selected MNDWI artifact and refuses a silent rebind',async t=>{
  const Dialog=await compileComponent(new URL('../src/workbench/ToolDialog.tsx',import.meta.url),'ToolDialog');
  const v=await domHarness();t.after(()=>v.cleanup());
  const sent=[];
  globalThis.fetch=async(_,options)=>{
    const req=JSON.parse(options.body);
    if(req.method==='POST')sent.push(req.body);
    return {ok:true,json:async()=>({data:req.method==='GET'?{implementations:[]}:{id:'from-index'}})};
  };
  const result={id:'index-layer',name:'教学 · MNDWI',resource:{kind:'artifact',id:'index-result',version:'sha256:original-index-version'}};
  const props={tool,project:{id:'p',layers:[layer,result]},offset:0,
    fixedSelection:{layerId:result.id,field:'source',resource:{...result.resource}},contents:{
      a:{kind:'raster',descriptor:{count:2}},[result.id]:{kind:'raster',descriptor:{count:1,bands:[{index:1,name:'MNDWI',dtype:'float32'}]}}
    },onAccepted(){},onClose(){}};
  await v.render(React.createElement(Dialog,props));
  const selected=v.container.querySelector('[aria-label="固定 MNDWI 输入"]');
  assert.ok(selected.disabled);assert.equal(selected.value,'index-result');
  assert.match(v.container.querySelector('[aria-label="本次分析的固定输入"]').textContent,/教学 · MNDWI.*index-result.*波段 1.*float32/);
  await v.render(React.createElement(Dialog,{...props,project:{...props.project,layers:[layer,{...result,resource:{...result.resource,version:'changed'}}]}}));
  assert.match(v.container.textContent,/来源成果已变化/);
  assert.equal(v.container.querySelector('footer button.gs-primary').disabled,true);
  assert.deepEqual(sent,[]);
  await v.render(React.createElement(Dialog,props));
  await v.click(v.container.querySelector('footer button.gs-primary'));
  assert.deepEqual(sent[0].input.source,{kind:'artifact',id:'index-result'});assert.equal(sent[0].input.band,1);
});

test('tutorial result is the published final step by identity, never the source or a same-name rebound layer',()=>{
 const raw={id:'raw',resource:{kind:'raster',id:'file'}},index={id:'index1',resource:{kind:'artifact',id:'idx'}},mask={id:'mask1',resource:{kind:'artifact',id:'mask_art'}};
 const run={status:'succeeded',steps:[{id:'index',status:'succeeded',output_layer_id:'index1',artifact_id:'idx'},{id:'mask',status:'succeeded',output_layer_id:'mask1',artifact_id:'mask_art'}]};
 for(const layers of [[raw,mask,index],[index,mask,raw]])assert.equal(tutorialResultLayer('water',run,layers),mask);
 assert.equal(tutorialResultLayer('water',{...run,status:'running'},[raw,index,mask]),null);
 assert.equal(tutorialResultLayer('water',run,[raw,index,{...mask,resource:{kind:'artifact',id:'wrong'}}]),null);
});
