import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent, domHarness, React} from './helpers/react-dom.mjs';
const file=new URL('../src/workbench/modelBuilder/ModelEngineReview.tsx',import.meta.url);
const Review=await compileComponent(file,'EngineReview');
const Receipt=await compileComponent(file,'EngineReceipt');
test('model engine review shows topological order, probe result and algorithm without asserting execution',async t=>{
  const v=await domHarness(); t.after(()=>v.cleanup());
  const base={tool_version:'2.0.0',location:'gis-service',selection:'explicit'};
  const nodes=[{id:'b',label:'缓冲'},{id:'a',label:'筛选'}];
  const plan={b:{...base,implementation_id:'qgis',tool_id:'vector.buffer',availability:'runtime_checked',engine_version:'3.40.x',algorithm_id:'native:buffer'},
    a:{...base,implementation_id:'python',tool_id:'vector.query',availability:'registered',selection:'default'}};
  await v.render(React.createElement(Review,{graph:{nodes},order:['a','b'],plan}));
  const rows=[...v.container.querySelectorAll('li')].map(el=>el.textContent);
  assert.match(rows[0],/筛选.*Python.*工具默认/);
  assert.match(rows[1],/缓冲.*QGIS 3.40.x.*原生运行时可用.*native:buffer/);
  assert.match(v.container.textContent,/检查不执行算法/);
});
test('engine receipt distinguishes requested-only, explicit fallback, and native empty shortcut',async t=>{
  const v=await domHarness(); t.after(()=>v.cleanup());
  const plan={implementation_id:'browser-jsts'};
  await v.render(React.createElement(Receipt,{step:{},plan}));
  assert.match(v.container.textContent,/计划：browser-jsts/);
  await v.render(React.createElement(Receipt,{step:{execution:{implementation_id:'python',engine_version:'3.12.16'}},plan}));
  assert.match(v.container.textContent,/实际：Python 3.12.16.*与原计划不同/);
  await v.render(React.createElement(Receipt,{step:{execution:{implementation_id:'qgis',mode:'empty_shortcut'}}}));
  assert.match(v.container.textContent,/空输入：未调用 QGIS 原生算法/);
  await v.render(React.createElement(Receipt,{step:{}}));
  assert.equal(v.container.textContent,'');
});
