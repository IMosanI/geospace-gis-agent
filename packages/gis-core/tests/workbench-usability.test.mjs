import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent, domHarness, React} from './helpers/react-dom.mjs';
const mockMap={name:'map',setup(build){build.onResolve({filter:/^\.\/MapPane$/},()=>({path:'map',namespace:'mock'}));build.onLoad({filter:/.*/,namespace:'mock'},()=>({contents:'export const MapPane=()=>null;',loader:'js'}));}};
const Workbench=await compileComponent(new URL('../src/workbench/Workbench.tsx',import.meta.url),'Workbench',[mockMap]);
const project=id=>({id,name:id,revision:1,layers:[],view:{center:[100,30],zoom:9,basemap:'blank',crs:'EPSG:4326',mode:'2d'}});
const tasks=[{id:'python',status:'queued',request:{tool_id:'python.run',output_name:'核对学校数据',input:{code:'result = 42'}},execution:{confirmed:false}}];
async function setup(t,width=1000){
  const v=await domHarness(); t.after(()=>v.cleanup());
  const previous=globalThis.ResizeObserver;globalThis.ResizeObserver=class{observe(){}disconnect(){}};
  t.after(()=>{if(previous===undefined)delete globalThis.ResizeObserver;else globalThis.ResizeObserver=previous;});
  Object.defineProperty(v.window.HTMLElement.prototype,'clientWidth',{get:()=>width});Object.defineProperty(v.window.HTMLElement.prototype,'clientHeight',{get:()=>600});
  globalThis.fetch=async(url,options)=>{
    if(url==='/api/geospace/status')return {ok:true,status:200,json:async()=>({state:'ready',message:'connected'})};
    const call=JSON.parse(options.body);
    const data=call.path==='/v1/projects'?{projects:[project('p'),project('q')]}:call.path==='/v1/tools'?{tools:[]}:call.path.endsWith('/python/environment')?{python_version:'3.12',packages:{}}:call.path.endsWith('/tasks')?{tasks:call.path.includes('/p/')?tasks:[]}:project(call.path.endsWith('/q')?'q':'p');
    return {ok:true,json:async()=>({media_type:'application/json',data})};
  };
  return v;
}
test('primary workflow opens upload and task results; task filters reset on project switch without remounting chat',async t=>{
  const v=await setup(t);let mounts=0;
  function Assistant(){React.useEffect(()=>{mounts++;},[]);return React.createElement('textarea',{'aria-label':'test chat',defaultValue:'保留的草稿'});}
  await v.render(React.createElement(Workbench,{renderAssistant:()=>React.createElement(Assistant)}));
  assert.ok(v.container.querySelector('[aria-label="空工程引导"]'));
  let uploads=0;v.container.querySelector('input[type=file]').click=()=>uploads++;
  await v.click(v.container.querySelector('.gs-quick-actions .gs-primary'));assert.equal(uploads,1);
  await v.click(v.container.querySelector('.gs-quick-actions button[aria-pressed]'));
  assert.equal(v.container.querySelector('.gs-tasks-content').hidden,false);assert.equal(v.container.querySelector('.gs-assistant-content').hidden,true);
  await v.setInput(v.container.querySelector('[aria-label="搜索任务与成果"]'),'核对');
  await v.click([...v.container.querySelectorAll('.gs-task button')].find(b=>b.textContent==='查看代码并确认'));
  assert.equal(v.container.querySelector('[aria-label="Python代码"]').value,'result = 42');
  const select=v.container.querySelector('[aria-label="选择GIS工程"]');select.value='q';
  await v.event(select,new v.window.Event('change',{bubbles:true}));
  assert.equal(v.container.querySelector('[aria-label="搜索任务与成果"]').value,'');assert.equal(v.container.querySelectorAll('.gs-task').length,0);
  assert.equal(v.container.querySelector('[aria-label="Python代码"]'),null);
  await v.click([...v.container.querySelectorAll('.gs-tabs button')].find(b=>b.textContent==='GIS 助手'));
  assert.equal(v.container.querySelector('[aria-label="test chat"]').value,'保留的草稿');assert.equal(mounts,1);
});
test('narrow workbench can open and dismiss tasks even when sidebars cannot fit beside the map',async t=>{
  const v=await setup(t,390);
  await v.render(React.createElement(Workbench,{renderAssistant:()=>null}));
  assert.equal(v.container.querySelector('.gs-right').style.display,'none');
  await v.click(v.container.querySelector('.gs-task-status'));
  assert.equal(v.container.querySelector('.gs-right-overlay').style.display,'flex');assert.equal(v.container.querySelector('.gs-tasks-content').hidden,false);
  assert.equal(v.container.querySelector('[aria-label="调整助手栏宽度"]'),null);
  await v.click(v.container.querySelector('[aria-label="隐藏GIS助手栏"]'));
  assert.equal(v.container.querySelector('.gs-right').style.display,'none');
  await v.click(v.container.querySelector('[aria-label="切换GIS助手栏"]'));
  assert.equal(v.container.querySelector('.gs-right').style.display,'flex');assert.equal(v.container.querySelector('.gs-assistant-content').hidden,false);
});
