import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent, domHarness, React, deferred} from './helpers/react-dom.mjs';

const TaskPanel = await compileComponent(new URL('../src/workbench/TaskPanel.tsx', import.meta.url), 'TaskPanel');
const task = (id, status, extra={}) => ({id, status, request: {tool_id: 'vector.buffer', output_name: id}, ...extra});
const defaults = {tools: [], contents: {}, notice: '', pythonEnabled: true, onResult(){}, onDiagnostics(){}, onPython(){}, onTable(){}, onMap(){}, onDownload(){}, async onCancel(){}};
const button = (v, label) => [...v.container.querySelectorAll('button')].find(b => b.textContent === label);

test('task panel prioritizes active work and combines status with normalized name search', async t => {
  const v = await domHarness(); t.after(() => v.cleanup());
  const tasks = [task('学校缓冲区', 'succeeded'), task('ＤＥＭ 高程', 'failed'), task('待运行', 'queued'), task('计算中', 'running'), task('取消中', 'cancelling'), task('已停止', 'cancelled')];
  await v.render(React.createElement(TaskPanel, {...defaults, tasks}));
  const rows = () => [...v.container.querySelectorAll('.gs-task strong')].map(node => node.textContent);
  assert.deepEqual(rows(), ['待运行', '计算中', '取消中', '学校缓冲区', 'ＤＥＭ 高程', '已停止']);
  await v.click(button(v, '需关注 (2)')); assert.deepEqual(rows(), ['ＤＥＭ 高程', '已停止']);
  await v.setInput(v.container.querySelector('input'), 'dem'); assert.deepEqual(rows(), ['ＤＥＭ 高程']);
  await v.click(button(v, '已完成 (1)')); assert.equal(rows().length, 0);
  await v.click(button(v, '清除筛选')); assert.equal(rows().length, 6);
  await v.click(button(v, '进行中 (3)')); assert.deepEqual(rows(), ['待运行', '计算中', '取消中']);
});

test('result, diagnostic, Python review, table, map and download actions retain exact task identities', async t => {
  const v = await domHarness(); t.after(() => v.cleanup()); const calls = [];
  const tasks = [task('空间成果', 'succeeded', {output_layer_id:'layer',artifact_id:'artifact'}), task('失败任务', 'failed'), task('脚本', 'queued', {request:{tool_id:'python.run'},execution:{confirmed:false}}), task('表格', 'succeeded', {request:{tool_id:'db.query'},artifact_id:'table'}), task('地图', 'succeeded', {request:{tool_id:'map.thematic'},artifact_id:'map'})];
  await v.render(React.createElement(TaskPanel, {...defaults, tasks, contents:{layer:{kind:'vector',geojson:{type:'FeatureCollection',features:[]}}}, onResult:id=>calls.push(['result',id]),onDiagnostics:id=>calls.push(['diagnostics',id]),onPython:id=>calls.push(['python',id]),onTable:id=>calls.push(['table',id]),onMap:id=>calls.push(['map',id]),onDownload:task=>calls.push(['download',task.id])}));
  for(const label of ['查看空结果说明','查看诊断','查看代码并确认','查看表格','查看地图','下载成果']) await v.click(button(v,label));
  assert.deepEqual(calls,[['result','layer'],['diagnostics','失败任务'],['python','脚本'],['table','表格'],['map','map'],['download','空间成果']]);
  assert.match(v.container.textContent,/待确认代码/);
});

test('cancellation prevents duplicate requests, reports errors and permits retry', async t => {
  const v = await domHarness(); t.after(() => v.cleanup()); const wait = deferred(); let calls = 0;
  await v.render(React.createElement(TaskPanel, {...defaults,tasks:[task('t','running')],onCancel:()=>{calls++;return wait.promise;}}));
  await v.click(button(v,'取消任务')); assert.equal(button(v,'正在取消…').disabled,true);
  await v.click(button(v,'正在取消…')); assert.equal(calls,1);
  await React.act(async()=>wait.reject(new Error('服务繁忙，请重试')));
  assert.match(v.container.querySelector('[role=alert]').textContent,/服务繁忙/);
  assert.equal(button(v,'取消任务').disabled,false);
});

test('search finds localized tool names and empty state gives the next step', async t => {
  const v = await domHarness(); t.after(() => v.cleanup());
  await v.render(React.createElement(TaskPanel,{...defaults,tasks:[]}));
  assert.match(v.container.textContent,/添加数据后/);
  const tools=[{id:'vector.buffer',name:'Buffer',localizations:{'zh-CN':{name:'缓冲区',description:'',aliases:[]}}}];
  await v.render(React.createElement(TaskPanel,{...defaults,tasks:[task('学校100米','succeeded')],tools}));
  await v.setInput(v.container.querySelector('input'),'缓冲区');
  assert.equal(v.container.querySelectorAll('.gs-task').length,1);
});

test('only a published successful MNDWI result can start Otsu',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());
 const result=task('m','succeeded',{output_layer_id:'out',artifact_id:'exact',request:{tool_id:'raster.index',input:{index:'MNDWI'}}});
 const calls=[];
 await v.render(React.createElement(TaskPanel,{...defaults,onOtsu:arg=>calls.push(arg),tasks:[
   result,{...result,id:'hidden',output_layer_id:null},{...result,id:'bad',status:'failed'},
   {...result,id:'other',request:{tool_id:'raster.index',input:{index:'NDVI'}}}
 ]}));
 const actions=[...v.container.querySelectorAll('button')].filter(b=>b.textContent.includes('Otsu'));
 assert.equal(actions.length,1);
 await v.click(actions[0]);
 assert.equal(calls[0],result);
});
