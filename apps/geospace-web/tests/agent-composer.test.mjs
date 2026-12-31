import test from 'node:test';
import assert from 'node:assert/strict';
import {React, act, compileComponent, domHarness, deferred} from '../../../packages/gis-core/tests/helpers/react-dom.mjs';

const Composer=await compileComponent(new URL('../src/AgentComposer.tsx',import.meta.url),'AgentComposer');
const Config=await compileComponent(new URL('../src/ModelConfigWorkspace.tsx',import.meta.url),'ModelConfigWorkspace');
const state={configured:true,model:'vendor/demo',provider:'vendor',nativeWindow:1048576,contextWindow:null,
  reasoningEffort:'high',lastTokens:8192,status:'idle',session_id:'session'};

async function fixture(t,initial=''){
  const v=await domHarness();
  t.after(()=>v.cleanup());
  const sent=[],actions=[];
  const channel={full:true,upload:()=>actions.push('upload'),study:()=>actions.push('study')};
  function App({status,waiting}){
    const [draft,setDraft]=React.useState(initial);
    const [plan,setPlan]=React.useState(false);
    const [selected,setSelected]=React.useState([]);
    return React.createElement(Composer,{state:{...state,status},channel,waiting,input:React.useRef(null),
      plan,setPlan,draft,setDraft,selected,setSelected,send:b=>sent.push(b),stop:()=>actions.push('stop'),onError:assert.fail});
  }
  const render=(status='idle',waiting=false)=>v.render(React.createElement(App,{status,waiting}));
  await render();
  const find=selector=>v.container.querySelector(selector);
  const field=find('textarea');
  const type=async value=>act(async()=>{
    Object.getOwnPropertyDescriptor(v.window.HTMLTextAreaElement.prototype,'value').set.call(field,value);
    field.dispatchEvent(new v.window.Event('input',{bubbles:true}));
  });
  const key=(el,key,opts={})=>v.event(el,new v.window.KeyboardEvent('keydown',{key,bubbles:true,cancelable:true,...opts}));
  const item=s=>[...v.container.querySelectorAll('[data-option]')].find(b=>b.textContent.startsWith(s));
  return {...v,render,find,field,item,type,key,sent,actions};
}

test('composer keeps model details out of chat and sends the selected GIS direction and plan only',async t=>{
  const v=await fixture(t,'比较服务范围');
  assert.equal(v.find('select, progress, input[type=number]'),null);
  assert.equal(v.find('.composer-model').textContent,'demo');
  assert.doesNotMatch(v.container.textContent,/思考强度|上下文窗口|token/);
  await v.click(v.find('.composer-mode'));await v.click(v.item('仅计划'));
  await v.click(v.find('.composer-mode'));await v.click(v.item('空间分析'));
  assert.match(v.find('.composer-mode').textContent,/空间分析 · 仅计划/);
  await v.key(v.field,'Enter',{isComposing:true});
  await v.key(v.field,'Enter',{shiftKey:true});
  await v.key(v.field,'Enter',{keyCode:229});
  assert.equal(v.sent.length,0);
  await v.key(v.field,'Enter');
  assert.deepEqual(v.sent,[{text:'[空间分析] 比较服务范围',references:[],plan:true,study:undefined}]);
  await v.render('running');
  assert(v.find('.composer-mode').disabled);
  await v.click(v.find('[aria-label=停止助手]'));
  assert.deepEqual(v.actions,['stop']);
  await v.render('idle',true);
  assert(v.find('button[type=submit]').disabled);
});

test('reference picker cancels pending work on Escape, ignores late data and preserves the draft',async t=>{
  const v=await fixture(t,'分析');
  const pending=deferred();
  let signal;
  globalThis.fetch=async(url,options)=>{
    assert.equal(url,'/api/geospace/references');
    signal=options.signal;
    return pending.promise;
  };
  await v.click(v.find('.composer-add'));await v.click(v.item('引用图层或成果'));
  assert(v.find('.composer-search'));
  const event=await v.key(v.find('input[type=search]'),'Escape');
  assert(event.defaultPrevented);
  assert(signal.aborted);
  assert.equal(document.activeElement,v.field);
  await act(async()=>pending.resolve({ok:true,json:async()=>({references:[{id:'late',name:'旧数据'}]})}));
  assert.equal(v.find('.composer-popover'),null);
  assert.equal(v.field.value,'分析');
  await v.click(v.find('.composer-add'));
  await v.event(document.body,new v.window.Event('pointerdown',{bubbles:true}));
  assert.equal(v.find('.composer-popover'),null);
});

test('at-sign opens searchable references, includes versioned selections, and leaves email addresses alone',async t=>{
  const v=await fixture(t);
  const ref={project_id:'p',name:'居民点',type:'selection',id:'pts',version:'v2',indices:[1,4]};
  globalThis.fetch=async()=>({ok:true,json:async()=>({references:[ref,{...ref,id:'b',name:'其他'}]})});
  await v.type('report');await v.type('report@');
  assert.equal(v.find('.composer-popover'),null);
  await v.type('使用');await v.type('使用@');
  assert.equal(v.field.value,'使用');
  const filter=v.find('input[type=search]');
  await v.setInput(filter,'找不到');await v.key(filter,'Enter');
  assert.deepEqual(v.actions,[]);
  await v.setInput(filter,'居民');await v.key(filter,'Enter');
  assert(v.find('[aria-label=取消引用居民点]'));
  await v.submit(v.find('form'));
  const {name,...expected}=ref;
  assert.deepEqual(v.sent[0].references,[expected]);
  await v.click(v.find('[aria-label=取消引用居民点]'));
  assert(!v.find('.composer-chips'));
});

test('command keyboard navigation does not send a message or run an ambiguous prefix',async t=>{
  const v=await fixture(t);
  await v.type('/');
  await v.key(v.field,'Enter');
  assert.deepEqual(v.actions,[]);
  assert.deepEqual(v.sent,[]);
  await v.key(document.activeElement,'Escape');
  assert(!v.find('.composer-popover'));
  await v.type('/import');
  await v.key(v.field,'Enter');
  assert.deepEqual(v.actions,['upload']);
  assert.equal(v.field.value,'');
  await v.type('分析路网');await v.click(v.find('.composer-add'));await v.click(v.item('生成分析模型'));
  assert.match(v.field.value,/^分析路网\n请为当前工程/);
});

test('model configuration alone shows request usage, restores native capacity and saves the selected effort',async t=>{
  const v=await domHarness();t.after(()=>v.cleanup());
  const settings={provider:'vendor',model:'demo',protocols:['openai-completions'],maxTokens:512,
    providers:{vendor:{api:'openai-completions',models:[{id:'demo',contextWindow:32768,nativeWindow:1048576,reasoningEffort:'high'}]}}};
  let saved;
  globalThis.fetch=async(url,options)=>{
    assert.equal(url,'/api/app/model-config');
    if(options.method==='PUT')saved=JSON.parse(options.body);
    return {ok:true,json:async()=>saved||settings};
  };
  await v.render(React.createElement(Config,{usage:{provider:'vendor',model:'demo',capacity:32768,used:8192}}));
  assert.equal(v.container.querySelector('progress').value,.25);
  await v.render(React.createElement(Config,{usage:{provider:'vendor',model:'demo',capacity:1048576,used:1333}}));
  assert.match(v.container.querySelector('.app-model-usage').textContent,/0\.13%/);
  const btn=text=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===text);
  const effort=v.container.querySelector('[aria-label=思考强度]');
  effort.value='medium';await v.event(effort,new v.window.Event('change',{bubbles:true}));
  await v.click(btn('恢复原生'));
  const win=v.container.querySelector('input[list]');
  assert.equal(win.value,'');assert.match(win.placeholder,/原生 · 1M/);
  await v.click(btn('保存并应用'));
  const entry=saved.providers.vendor.models[0];
  assert.equal(entry.reasoningEffort,'medium');
  assert.equal(entry.nativeWindow,1048576);
  assert(!Object.hasOwn(entry,'contextWindow'));
});
