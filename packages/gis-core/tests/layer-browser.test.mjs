import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';
import {browseLayers} from '../src/workbench/layerBrowser.ts';

const layers=['Hill','Roads','Hill shade'].map((name,i)=>({
  name,id:String(i),style:{opacity:1},visible:i!==1,resource:{kind:i===1?'dataset':'raster'}
}));
const contents=Object.fromEntries(layers.map((l,i)=>[l.id,{kind:i===1?'vector':'raster',descriptor:{crs:i===1?'EPSG:4326':'EPSG:3857'}}]));

test('filtering keeps original order indices and reveals matches in collapsed groups',()=>{
  const grouped=[{members:['2'],collapsed:true}];
  const query=(text='',scope='all')=>browseLayers(layers,contents,grouped,false,text,scope);
  assert.deepEqual(query().ordered.map(l=>l.id),['0','1']);
  assert.deepEqual(query('hill').ordered.map(l=>l.id),['2','0']);
  assert.deepEqual(query('epsg:4326','hidden').filtered.map(x=>x.index),[1]);
  assert.equal(query('','raster').count,2);
});

test('isolate restores previous visibility and filtered actions only affect matches',async t=>{
  const LayerList=await compileComponent(new URL('../src/workbench/LayerList.tsx',import.meta.url),'LayerList');
  const v=await domHarness();t.after(()=>v.cleanup());
  let changed;
  await v.render(React.createElement(LayerList,{layers,contents,selected:'1',sourceStatus:()=>null,
    onBatchVisibility:values=>{changed=values;}}));
  const click=text=>v.click([...v.container.querySelectorAll('button')].find(b=>b.textContent===text));
  await click('仅看当前');
  assert.deepEqual(changed,{'0':false,'1':true,'2':false});
  await click('恢复显隐');
  assert.deepEqual(changed,{'0':true,'1':false,'2':true});
  await v.setInput(v.container.querySelector('input[type=search]'),'Road');
  await click('显示匹配');
  assert.deepEqual(changed,{'1':true});
});

test('a collapsed parent hides descendants until favorite or lock filtering',()=>{
  const groups=[{name:'A',members:['1'],collapsed:true},{name:'A/B',members:['0'],collapsed:false}];
  const view=scope=>browseLayers(layers,contents,groups,false,'',scope,{'0':{favorite:true},'1':{locked:true}});
  assert.deepEqual(view('all').ordered.map(l=>l.id),['2']);
  assert.deepEqual(view('favorite').ordered.map(l=>l.id),['0']);
  assert.deepEqual(view('locked').ordered.map(l=>l.id),['1']);
});
