import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {Context} from '@deepseek-ai/cordis';
import {component} from '../src/native-component.mjs';
import {NativeExtensions,createSynchronizer,definitions} from '../src/native-extensions.mjs';

test('native components own their lifecycle, assistant contributions, and dependency readiness',async()=>{
  const ctx=new Context(),extensions=new NativeExtensions(),contributions=new Set();
  const core=await ctx.plugin({apply(child){child.provide('geospaceExtensions',{extensions,registerAssistant(assistant){assistant.effect(()=>{contributions.add('assistant');return ()=>contributions.delete('assistant');});}});}});
  const wms=await ctx.plugin(component('map.wms'));
  const geoserver=await ctx.plugin(component('publish.geoserver'));
  const assistant=await ctx.plugin({...component('assistant.gis'),inject:['geospaceExtensions']});
  const enabled=id=>extensions.snapshot().extensions.find(value=>value.id===id).enabled;
  assert.ok(enabled('publish.geoserver'));assert.ok(contributions.has('assistant'));
  await wms.dispose();await geoserver.inertia;
  assert.equal(enabled('map.wms'),false);assert.equal(enabled('publish.geoserver'),false);
  const restored=await ctx.plugin(component('map.wms'));await geoserver.inertia;
  assert.ok(enabled('publish.geoserver'));
  await assistant.dispose();assert.equal(contributions.size,0);assert.equal(enabled('assistant.gis'),false);
  await core.dispose();await geoserver.inertia;await restored.inertia;
  assert.equal(extensions.active.size,0);
  await geoserver.dispose();await restored.dispose();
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

test('the bundle exposes one core plus nineteen real native component rows',async()=>{
  const pkg=JSON.parse(await readFile(new URL('../package.json',import.meta.url),'utf8'));
  const patch=await readFile(new URL('../cordis.patch.yml',import.meta.url),'utf8');
  assert.equal(definitions.length,19);
  for(const value of definitions){
    assert.equal(pkg.exports['./'+value.slug],'./dist/components/'+value.slug+'.js');
    assert.ok(patch.includes("name: '@geospace/dsh-gis/"+value.slug+"'"));
    const loaded=component(value.id);
    assert.ok(loaded.inject.includes('geospaceExtensions'));assert.equal(typeof loaded.apply,'function');
    assert.equal(loaded.meta.title,value.name);
  }
  assert.equal((patch.match(/- id: geospace/g)||[]).length,20);
});
