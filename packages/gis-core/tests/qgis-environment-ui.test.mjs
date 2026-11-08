import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';
const Environment=await compileComponent(new URL('../src/workbench/QgisEnvironment.tsx',import.meta.url),'QgisEnvironment');
test('QGIS path picker detects, verifies and updates the catalog after saving',async t=>{
  const v=await domHarness();t.after(()=>v.cleanup());const calls=[];let changed=0;
  globalThis.fetch=async(url,options)=>{const call=JSON.parse(options.body);calls.push(call);return Response.json({status:200,data:{available:true,path:'/QGIS/bin/qgis_process',configured_path:call.method==='POST'?call.body.path:'',candidates:['/QGIS/bin/qgis_process'],version:'4.0',algorithm_count:5,message:'connected'}});};
  await v.render(React.createElement(Environment,{onChanged:()=>changed++}));
  const button=text=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===text);
  await v.click(button('QGIS 环境与路径'));
  assert.equal(calls[0].path,'/v1/providers/qgis/status');
  await v.setInput(v.container.querySelector('input'),'/Other QGIS/bin/qgis_process');
  await v.click(button('验证并使用此路径'));
  assert.equal(calls[1].body.path,'/Other QGIS/bin/qgis_process');assert.equal(changed,1);
  await v.click(button('恢复自动检测'));assert.equal(calls[2].body.path,null);
});
