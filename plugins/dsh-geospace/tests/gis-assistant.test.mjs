import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent,domHarness,React,act,deferred} from './helpers/react-dom.mjs';
const entry=new URL('../src/workbench/GisAssistant.tsx',import.meta.url);
const Assistant=await compileComponent(entry,'GisAssistant'),Scoped=await compileComponent(entry,'ScopedGisConversation');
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
 let selected;options.slots.views({renderSlot:(name,owner)=>{selected=[name,owner];return null;}});assert.deepEqual(selected,['conversation.session',{view:'chat'}]);assert.equal(options.slots.widthControls(),null);
 await act(async()=>v.container.querySelector('button').click());assert.deepEqual(open,['gis-session']);
});
