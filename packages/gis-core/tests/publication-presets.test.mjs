import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';

const press=(dom,label)=>dom.click([...dom.container.querySelectorAll('button')].find(b=>b.textContent.includes(label)));
test('RSEI publication presets set fixed ranges and change palette',async()=>{
 const tools=JSON.parse(await readFile(new URL('./fixtures/registered-tools.json',import.meta.url),'utf8')).tools;
 const component=await compileComponent(new URL('../src/workbench/CartographyDialog.tsx',import.meta.url),'CartographyDialog');
 const dom=await domHarness();
 try{
  const project={id:'test',layers:[{name:'RSEI',id:'A',resource:{kind:'raster',id:'one'}}]};
  await dom.render(React.createElement(component,{tool:tools.find(t=>t.id==='map.raster'),project,contents:{},offset:0,dockedRight:true}));
  const val=field=>dom.container.querySelector('[id$="-'+field+'"]').value;
  await press(dom,'RSEI 多期');
  assert.deepEqual(['vmin','vmax','gamma','cmap'].map(val),['0','1','1','YlGn']);
  await press(dom,'零中心');
  assert.deepEqual(['vmin','vmax','gamma','cmap','legend_loc'].map(val),['-1','1','1','BrBG','outside bottom']);
 }finally{await dom.cleanup()}
});
test('county chart preset enables signed bars and sorted values',async()=>{
 const component=await compileComponent(new URL('../src/workbench/FigureStudio.tsx',import.meta.url),'FigureStudio');
 const dom=await domHarness();
 try{
  await dom.render(React.createElement(component,{tasks:[],active:true}));
  await press(dom,'行政区增减排序');
  const find=(text,selector)=>[...dom.container.querySelectorAll('label')].find(l=>l.textContent.startsWith(text)).querySelector(selector);
  assert.equal(find('排序','select').value,'desc');
  assert.equal(find('小数位数','input').value,'4');
  assert.equal([...dom.container.querySelectorAll('label')].find(l=>l.textContent.includes('全页条形图')).querySelector('input').checked,true);
 }finally{await dom.cleanup()}
});
