import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';
import {maskReport} from '../src/workbench/modelBuilder/maskReport.mjs';
const file=new URL('../src/workbench/modelBuilder/MaskVerification.tsx',import.meta.url);
const Result=await compileComponent(file,'VerificationResult');
const Dialog=await compileComponent(file,'MaskVerification');
const grid={crs:'EPSG:32650',width:2,height:2,transform:[80,0,410360,0,-80,3268240],pixel_interpretation:'Area',
 valid_count:3,selected_count:1,validity_sha256:'a'.repeat(64),foreground_sha256:'b'.repeat(64)};
const base={run_id:'run-id',node_id:'result',source:'package',candidate:grid};
test('summary-only packages, changed definitions and shifted grids are never shown as verified',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());
 const show=result=>v.render(React.createElement(Result,{result:{...base,...result}}));
 await show({status:'summary_only',summary:{selected_count:1}});
 assert.match(v.container.textContent,/仅有统计摘要/);
 assert.equal(v.container.querySelector('.match'),null);
 await show({status:'grid_mismatch',reference:{...grid,transform:[80,0,410440,0,-80,3268240]},grid_checks:{affine:false}});
 assert.match(v.container.textContent,/仿射变换不一致/);
 assert.doesNotMatch(v.container.textContent,/IoU|差异栅格/);
 assert.ok(v.container.querySelector('details').open);
 await show({status:'equal',reference:grid,exact_match:true,definition_matches:false});
 assert.match(v.container.textContent,/输入已变化/);
 assert.equal(v.container.querySelector('.match'),null);
});
test('layer comparison pins a resource, offers both image formats, and hides stale results on rebind',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());
 const requests=[];
 globalThis.fetch=async(_url,{body})=>{
   requests.push(JSON.parse(body));
   return {ok:true,json:async()=>({status:200,data:{...base,source:'layer',status:'mask_mismatch',
     reference:grid,common_valid:2,validity_diff:2,label_diff_on_common_valid:1,foreground_iou_common_valid:0,
     difference_png:'AAAA',difference_tiff:'BBBB'}})};
 };
 const run={id:'run-id',status:'succeeded',graph:{name:'Poyang'},created_at:'2025-01-01',revision:1,
  outputs:[{kind:'raster',node_id:'result',name:'Result',layer_id:'self'}]};
 const contents={self:{kind:'raster',descriptor:{count:1}},ref:{kind:'raster',descriptor:{count:1}},rgb:{kind:'raster',descriptor:{count:3}}};
 const render=version=>v.render(React.createElement(Dialog,{run,contents,project:{id:'proj',layers:[
   {id:'self',name:'Result',resource:{id:'o'}},{id:'rgb',name:'RGB',resource:{id:'other'}},
   {id:'ref',name:'Reference',resource:{kind:'raster',id:'r',version}}]}}));
 await render('one');await v.click(v.container.querySelector('button'));
 const selection=v.container.querySelectorAll('select')[1];
 assert.equal(selection.options.length,2);
 selection.selectedIndex=1;await v.event(selection,new v.window.Event('change',{bubbles:true}));
 assert.equal(requests[0].path,'/v1/projects/proj/model-runs/run-id/verify');
 assert.deepEqual(requests[0].body,{node_id:'result',reference_layer_id:'ref',include_difference_tiff:true,expected_resource:{kind:'raster',id:'r',version:'one'}});
 assert.match(v.container.textContent,/IoU0\.000000/);
 assert.equal(v.container.querySelectorAll('a[download]').length,2);
 assert.match(v.container.textContent,/离线报告 HTML/);
 await render('two');
 assert.match(v.container.textContent,/版本发生变化/);
 assert.equal(v.container.querySelector('img'),null);
 assert.equal(requests.length,1);
});

test('offline mask report escapes names, embeds only PNG and records verification limits',()=>{
 const data={...base,source:'layer',status:'mask_mismatch',reference:grid,
   common_valid:2,label_diff_on_common_valid:1,foreground_iou_common_valid:0,
   difference_png:'iVBORw0KGgoAAA==',difference_tiff:'large-binary-data'};
 const page=(result)=>maskReport([{result,referenceName:'<img src=x onerror=1>',outputName:'A & B'}],'</title><script>test</script>');
 const ready=page(data);
 assert.match(ready,/default-src 'none'/);
 assert.doesNotMatch(ready,/<script|<img src=x|large-binary-data|https?:\/\//i);
 assert.match(ready,/&lt;img src=x onerror=1&gt;.*A &amp; B/);
 assert.match(ready,/data:image\/png;base64,iVBOR/);
 assert.match(ready,/目标交并比 IoU.*0\.000000/);
 const example={...grid,width:467,height:752};
 assert.match(page({...data,candidate:example}),/10 km<b>网格北 ↑/);
 for(const candidate of [{...example,crs:'EPSG:4326'},{...example,transform:[80,1,0,0,-80,0]},
                          {...example,transform:[40,0,0,0,-80,0]}]){
   assert.doesNotMatch(page({...data,candidate}),/网格北/);
 }
 assert.throws(()=>page({...data,difference_png:'iVBORw0KGgo" onload="oops'}),/无法读取差异图/);
 const shifted=page({...data,status:'grid_mismatch',grid_checks:{affine:false}});
 assert.match(shifted,/仿射变换不一致/);
 assert.doesNotMatch(shifted,/交并比|<img /);
 assert.doesNotMatch(page({...data,status:'no_common_valid',common_valid:0}),/交并比/);
 assert.match(page({...base,status:'summary_only'}),/数量相同也不能证明位置相同/);
 const changed=page({...base,status:'equal',definition_matches:false,exact_match:true});
 assert.match(changed,/不能据此确认原实验复现/);
 assert.doesNotMatch(changed,/class="verdict match"/);
});
