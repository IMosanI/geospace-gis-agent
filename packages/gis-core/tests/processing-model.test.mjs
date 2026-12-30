import test from 'node:test';
import assert from 'node:assert/strict';
import {processingInput,appendBinding,outputKind,studyGraph} from '../src/workbench/modelBuilder/processing.mjs';
import {inputPorts} from '../src/workbench/modelBuilder/referencePorts.mjs';
import {graphIssues,importGraph} from '../src/workbench/modelBuilder/graph.mjs';

test('Processing lists, named destinations and model ports',()=>{
  const p={kind:'resource',name:'LAYERS',resource_kind:'multiple',allowed_resource_kinds:['raster']};
  const c={parameters:{LAYERS:p},outputs:{A:{kind:'vector'},B:{kind:'raster'}}};
  const parameters=processingInput('native:test',c,'B');
  appendBinding(parameters,p,'raster');
  const node={tool_id:'qgis.run',parameters};
  const tool={id:'qgis.run',contracts:{'native:test':c},reference_lists:['rasters']};
  assert.equal(outputKind(tool,node),'raster');
  assert.deepEqual(parameters.bindings.LAYERS,['raster:0','raster:1']);
  assert.deepEqual(inputPorts(tool,node).map(x=>x.label),['LAYERS','LAYERS']);
});

test('Ganzhou study is portable and rejects a raster on a vector port',()=>{
  const layers=['赣州18县区','RSEI_2001','RSEI_2011','RSEI_2021','RSEI_delta'].map((name,i)=>({name,id:'l'+i}));
  const graph=importGraph(JSON.stringify(studyGraph(layers)));
  const tools=[{id:'qgis.run',reference_lists:['rasters','sources'],contracts:Object.fromEntries(['fixgeometries','dissolve','zonalstatisticsfb'].map(x=>['native:'+x,{outputs:{OUTPUT:{kind:'vector'}}}]))},
    {id:'raster.clip_mask',ports:[{name:'mask',kind:'vector'},{name:'source',kind:'raster'}],output_type:'raster'}];
  const kinds=Object.fromEntries(layers.map((l,i)=>[l.id,i?'raster':'vector']));
  assert.deepEqual(graphIssues(graph,tools,kinds),[]);
  graph.edges[0].source='r2001';
  assert.ok(graphIssues(graph,tools,kinds).some(x=>x.message.includes('类型不匹配')));
});
