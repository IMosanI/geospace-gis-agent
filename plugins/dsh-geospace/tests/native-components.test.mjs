import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {Context} from '@deepseek-ai/cordis';
import {component} from '../src/native-component.mjs';
import {NativeExtensions,createSynchronizer,definitions,components,coreCapabilities} from '../src/native-extensions.mjs';

test('subsystem components atomically own capabilities and wait for their core lifecycle',async()=>{
  const ctx=new Context(),extensions=new NativeExtensions(),contributions=new Set();
  const core=await ctx.plugin({apply(child){child.effect(()=>extensions.activateMany(coreCapabilities));child.provide('geospaceExtensions',{extensions,registerAssistant(assistant){assistant.effect(()=>{contributions.add('assistant');return ()=>contributions.delete('assistant');});}});}});
  const geoserver=await ctx.plugin(component('geoserver'));
  const analysis=await ctx.plugin(component('analysis'));
  const assistant=await ctx.plugin({...component('assistant'),inject:['geospaceExtensions']});
  const enabled=id=>extensions.snapshot().extensions.find(value=>value.id===id).enabled;
  assert.ok(enabled('publish.geoserver'));assert.ok(contributions.has('assistant'));
  const observations=[];const off=extensions.subscribe(()=>observations.push(extensions.snapshot()));
  await geoserver.dispose();
  assert.equal(observations.length,1);
  assert.equal(enabled('map.wms'),false);assert.equal(enabled('publish.geoserver'),false);
  const restored=await ctx.plugin(component('geoserver'));
  assert.equal(observations.length,2);assert.ok(enabled('map.wms'));assert.ok(enabled('publish.geoserver'));
  await analysis.dispose();
  for(const id of components.find(value=>value.id==='analysis').capabilities)assert.equal(enabled(id),false);
  assert.ok(enabled('workspace.packages'));assert.ok(enabled('workspace.drawing'));
  await assistant.dispose();assert.equal(contributions.size,0);assert.equal(enabled('assistant.gis'),false);
  off();await core.dispose();await restored.inertia;
  assert.equal(extensions.active.size,0);
  await restored.dispose();
});

test('one sync serializes changed native selections before allowing requests and retries failure',async t=>{
  const old=globalThis.fetch;t.after(()=>{globalThis.fetch=old;});
  const registry=new NativeExtensions(),lifetime=new AbortController(),calls=[];
  let release;const first=new Promise(resolve=>{release=resolve;});
  globalThis.fetch=async(url,options)=>{calls.push({url,body:JSON.parse(options.body)});if(calls.length===1)await first;return new Response('{}',{headers:{'content-type':'application/json'}});};
  const sync=createSynchronizer(registry,'http://127.0.0.1:8768',lifetime.signal);
  const a=sync(),b=sync();registry.activate('map.globe');release();await Promise.all([a,b]);
  assert.equal(calls.length,2);assert.ok(calls[0].body.disabled.includes('map.globe'));assert.ok(!calls[1].body.disabled.includes('map.globe'));
  await sync();assert.equal(calls.length,2);
  registry.activate('data.stac');globalThis.fetch=async()=>new Response('{}',{status:503});
  await assert.rejects(sync(),/同步失败/);
  globalThis.fetch=async()=>new Response('{}');await sync();
  lifetime.abort();await assert.rejects(sync(),/abort/i);
});

test('the bundle exposes nine subsystem rows and assigns each capability once',async()=>{
  const pkg=JSON.parse(await readFile(new URL('../package.json',import.meta.url),'utf8'));
  const patch=await readFile(new URL('../cordis.patch.yml',import.meta.url),'utf8');
  assert.equal(definitions.length,22);
  assert.equal(components.length,10);
  const assigned=[...coreCapabilities,...components.flatMap(value=>value.capabilities)];
  assert.deepEqual(assigned.toSorted(),definitions.map(value=>value.id).toSorted());
  for(const value of components){
    assert.equal(pkg.exports['./'+value.id],'./dist/components/'+value.id+'.js');
    assert.ok(patch.includes("name: '@geospace/dsh-gis/"+value.id+"'"));
    const loaded=component(value.id);
    assert.ok(loaded.inject.includes('geospaceExtensions'));assert.equal(typeof loaded.apply,'function');
    assert.equal(loaded.meta.title,value.name);
  }
  assert.equal((patch.match(/- id: geospace/g)||[]).length,11);
});
