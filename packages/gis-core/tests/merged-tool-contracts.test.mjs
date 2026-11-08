import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {contractFor,engineOptions} from '../src/processing/contract.mjs';
import {createToolCatalog,toolFormSchema} from '../src/workbench/toolCatalog.mjs';
import {validateForm} from '../src/workbench/toolForm.mjs';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';
const {tools}=JSON.parse(await readFile(new URL('fixtures/registered-tools.json',import.meta.url)));
test('metric and degree simplification retain distinct units and execution engines after merging catalogs',()=>{
  const catalog=createToolCatalog(tools),metric=catalog.find(tool=>tool.id==='vector.simplify'),degrees=catalog.find(tool=>tool.id==='vector.simplify_degrees');
  assert.ok(metric&&degrees);assert.ok(toolFormSchema(metric).properties.tolerance);assert.ok(toolFormSchema(degrees).properties.tolerance_degrees);
  assert.equal(contractFor(metric),undefined);assert.equal(contractFor(degrees).id,'browser-geolibre');
  assert.equal(engineOptions(metric,[{id:'python'}]).length,1);
  const source={kind:'dataset',id:'road'};
  assert.match(validateForm(toolFormSchema(metric),{source,tolerance_degrees:.001},metric.id),/tolerance/);
  assert.equal(validateForm(toolFormSchema(degrees),{source,tolerance_degrees:.001},degrees.id),'');
});
test('statistics produced by the remote tools remain accessible from the shared task panel',async t=>{
  const TaskPanel=await compileComponent(new URL('../src/workbench/TaskPanel.tsx',import.meta.url),'TaskPanel'),v=await domHarness();t.after(()=>v.cleanup());let artifact;
  await v.render(React.createElement(TaskPanel,{tasks:[{id:'summary',status:'succeeded',artifact_id:'report',request:{tool_id:'vector.summary'}}],tools,contents:{},notice:'',pythonEnabled:false,onReport:id=>artifact=id,onResult(){},onDiagnostics(){},onPython(){},onTable(){},onMap(){},onDownload(){},async onCancel(){}}));
  await v.click([...v.container.querySelectorAll('button')].find(button=>button.textContent==='查看统计报告'));assert.equal(artifact,'report');
});
