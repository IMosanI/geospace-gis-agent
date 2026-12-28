import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent,domHarness,React,act,deferred} from './helpers/react-dom.mjs';
const entry=new URL('../src/workbench/GisAssistant.tsx',import.meta.url);
const Assistant=await compileComponent(entry,'GisAssistant'),Scoped=await compileComponent(entry,'ScopedGisConversation');
test('map selection appends once to the scoped draft and waits while input is submitting',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const drafts=[];let phase='submitting';
 const props={sessionId:'gis',useSession:select=>select({removed:false,running:false}),useInput:select=>select({draft:'Existing question',phase}),inputActions:{setDraft:text=>drafts.push(text)},agentDraft:{id:'selection-1',text:'Selected feature version v1'},renderFactorySlot:()=>null};
 await v.render(React.createElement(Scoped,props));assert.deepEqual(drafts,[]);
 phase='idle';await v.render(React.createElement(Scoped,props));assert.deepEqual(drafts,['Existing question\n\nSelected feature version v1']);
 await v.render(React.createElement(Scoped,{...props}));assert.equal(drafts.length,1);
});
async function fixture(t){
 const v=await domHarness();t.after(()=>v.cleanup());const calls=[],refs=[],storage=v.window.localStorage;
 globalThis.fetch=async(_url,options)=>({ok:true,json:async()=>({cwd:'/gis/'+JSON.parse(options.body).project_id})});
 const ctx={sessions:{refresh:async()=>{},list:{getSnapshot:()=>({ids:refs.map(r=>r.id),byId:Object.fromEntries(refs.map(r=>[r.id,{cwd:r.cwd}]))})},create:async({cwd})=>{const id='session'+(refs.length+1);const ref={id,cwd,binding:{},ready:Promise.resolve(),release:()=>calls.push(['release',id])};refs.push(ref);calls.push(['create',id]);return id;},retain:id=>refs.find(r=>r.id===id)},uiConversation:{binding:()=>({activate:target=>calls.push(['activate',target])})},uiWorkspace:{openSession:id=>calls.push(['navigate',id])}};
 let providerReference;function Provider({session,children}){providerReference=session;return children;}
 const props={ctx,project:{id:'p'},SessionProvider:Provider,renderSlot:(name,owner)=>React.createElement('div',{'data-session-view':name},'native-conversation')};
 return {...v,props,calls,refs,storage,getReference:()=>providerReference};
}
test('assistant mounts an explicitly retained native Session and project refreshes do not replace its conversation',async t=>{
 const v=await fixture(t);await v.render(React.createElement(Assistant,v.props));assert.equal(v.container.textContent,'native-conversation');assert.equal(v.getReference(),v.refs[0]);
 await v.render(React.createElement(Assistant,{...v.props,project:{id:'p',revision:99}}));assert.equal(v.refs.length,1);assert.equal(v.calls.filter(c=>c[0]==='release').length,0);
 await v.render(React.createElement(Assistant,{...v.props,project:{id:'q'}}));assert.equal(v.refs.length,2);assert.deepEqual(v.calls.find(c=>c[0]==='release'),['release','session1']);assert.equal(v.getReference(),v.refs[1]);assert.ok(!v.calls.some(c=>c[0]==='navigate'));
 await v.render(null);assert.deepEqual(v.calls.at(-1),['release','session2']);
});
test('failed binding keeps errors in the workbench and retry recovers without navigation',async t=>{
 const v=await fixture(t);let failing=true;
 globalThis.fetch=async(_url,options)=>JSON.parse(options.body).session_id&&failing?{ok:false,json:async()=>({error:'GIS offline'})}:{ok:true,json:async()=>({cwd:'/gis/p'})};
 await v.render(React.createElement(Assistant,v.props));assert.match(v.container.textContent,/GIS offline/);assert.equal(v.calls.filter(c=>c[0]==='release').length,1);
 failing=false;await act(async()=>{v.container.querySelector('button').click();});assert.match(v.container.textContent,/native-conversation/);assert.equal(v.refs.length,1);
});
test('late history completion cannot display the former project or leak its reference',async t=>{
 const v=await fixture(t),late=deferred();let old;
 v.props.ctx.sessions.retain=id=>{const ref=v.refs.find(r=>r.id===id);if(ref.cwd==='/gis/p'){ref.ready=late.promise;old=ref;}return ref;};
 await v.render(React.createElement(Assistant,v.props));assert.match(v.container.textContent,/载入/);
 await v.render(React.createElement(Assistant,{...v.props,project:{id:'q'}}));assert.equal(v.getReference(),v.refs[1]);
 await act(async()=>{late.resolve();await late.promise;});assert.equal(v.getReference(),v.refs[1]);assert.equal(v.calls.filter(c=>c[0]==='release'&&c[1]===old.id).length,1);
});
test('native factory uses embedded variant and actual scoped identity; full view navigation requires its button',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());let input,options,open=[];const snapshot={running:true,removed:false};
 const props={sessionId:'gis-session',useSession:select=>select(snapshot),onOpenFull:id=>open.push(id),renderFactorySlot:(name,values,opts)=>{assert.equal(name,'conversation.content');input=values;options=opts;return React.createElement('div',{'data-native-factory':name},'native');}};
 await v.render(React.createElement(Scoped,props));assert.deepEqual(input,{variant:'embedded',phase:'active',hero:false});assert.match(v.container.textContent,/处理中/);assert.deepEqual(open,[]);
 let selected;await v.render(React.createElement(options.slots.views,{renderSlot:(name,owner)=>{selected=[name,owner];return null;}}));assert.deepEqual(selected,['conversation.session',{view:'chat'}]);assert.equal(options.slots.widthControls(),null);
 await v.render(React.createElement(Scoped,props));await act(async()=>v.container.querySelector('button').click());assert.deepEqual(open,['gis-session']);
});

test('embedded View persists the DSH 0.2.1 semantic draft and releases the binding',async t=>{
 const Embedded=await compileComponent(entry,'EmbeddedChatView'),v=await domHarness();t.after(()=>v.cleanup());
 const draft={text:'@GIS(ref)',references:[{offset:0,length:9,source:'geospace',ref:'ref',clipboardText:'@GIS(ref)',label:'学校'}]},saved=[];let writer,disposed=0;
 const props={renderSlot:()=>null,actions:{setDraft:value=>saved.push(value)},inputActions:{persistDraft:()=>writer(draft)},bindDraftPersistence:write=>{writer=write;return()=>disposed++;}};
 await v.render(React.createElement(Embedded,props));assert.deepEqual(saved,[draft]);assert.equal(saved[0],draft);
 await v.render(React.createElement(Embedded,{...props}));assert.equal(saved.length,1);
 await v.render(null);assert.equal(disposed,1);
});
test('embedded View still restores and mirrors the older DSH plain draft',async t=>{
 const Embedded=await compileComponent(entry,'EmbeddedChatView'),v=await domHarness();t.after(()=>v.cleanup());let writer,disposed=0;const restored=[],saved=[];
 await v.render(React.createElement(Embedded,{renderSlot:()=>null,useInput:select=>select({draft:''}),useStore:select=>select({draft:'旧工程草稿'}),actions:{setDraft:value=>saved.push(value)},inputActions:{setDraft:value=>restored.push(value)},bindDraftMirror:write=>{writer=write;return()=>disposed++;}}));
 assert.deepEqual(restored,['旧工程草稿']);writer('新文本');assert.deepEqual(saved,['新文本']);await v.render(null);assert.equal(disposed,1);
});

test('model request creates a draft without sending or replacing existing input',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const written=[];
 const state={draft:''},session={running:false,removed:false};
 const props={sessionId:'s',useSession:select=>select(session),useInput:select=>select(state),inputActions:{setDraft:text=>written.push(text)},onReference(){},renderFactorySlot:()=>null};
 await v.render(React.createElement(Scoped,props));
 const button=()=>[...v.container.querySelectorAll('button')].find(b=>b.textContent==='生成分析模型');
 await act(async()=>button().click());assert.equal(written.length,1);assert.ok(written[0].length>0);
 state.draft='User draft';await v.render(React.createElement(Scoped,props));assert.equal(button().disabled,true);await act(async()=>button().click());assert.equal(written.length,1);
 state.draft='';session.running=true;await v.render(React.createElement(Scoped,props));assert.equal(button().disabled,true);
});

test('a scoped DSH conversation remains mounted and retains its session while its shared result shelf is in use',async t=>{
 const v=await fixture(t);const Studio=await compileComponent(new URL('../../../packages/gis-core/src/workbench/AssistantStudio.tsx',import.meta.url),'AssistantStudio');
 const original=globalThis.fetch,calls=[];
 globalThis.fetch=async(url,opt)=>{
   if(url!=='/api/geospace/request')return original(url,opt);
   const path=JSON.parse(opt.body).path;calls.push(path);
   return {ok:true,json:async()=>({status:200,data:{project_id:'p',results:[{task_id:'registered-task',tool_id:'vector.buffer',status:'succeeded',name:'100 米缓冲区',kind:'vector',artifact_id:'a',output_layer_id:'l',resource:{kind:'artifact',id:'a',version:'1'},metrics:[{label:'要素数',value:2}]}]}})};
 };
 const opens=[];let mounted=0,unmounted=0;function Native(){React.useEffect(()=>{mounted++;return()=>unmounted++;},[]);return React.createElement('textarea',{'aria-label':'native composer',defaultValue:'工程草稿'});}
 await v.render(React.createElement(Studio,{project:v.props.project,onOpen:(...x)=>opens.push(x)},React.createElement(Assistant,{...v.props,renderSlot:()=>React.createElement(Native)})));
 assert.equal(mounted,1);const reference=v.getReference();const tab=n=>[...v.container.querySelectorAll('[role=tab]')].find(x=>x.textContent===n);
 await v.click(tab('项目成果'));assert.deepEqual(calls,['/v1/projects/p/assistant-results']);assert.match(v.container.querySelector('.gs-ai-result').textContent,/100 米缓冲区/);
 await v.click([...v.container.querySelectorAll('.gs-ai-result button')].find(x=>x.textContent==='显示并定位图层'));assert.deepEqual(opens,[['p','registered-task','layer']]);
 await v.click(tab('对话'));assert.equal(v.container.querySelector('[aria-label="native composer"]').value,'工程草稿');
 assert.equal(v.getReference(),reference);assert.equal(mounted,1);assert.equal(unmounted,0);assert.equal(v.calls.filter(x=>x[0]==='release').length,0);
});
