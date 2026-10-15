import test from 'node:test';
import assert from 'node:assert/strict';
import GeoJSON from 'ol/format/GeoJSON.js';
import {graduatedModel,classifiedColor,numericVectorFields,classificationExpression} from '../src/workbench/vectorClassification.mjs';
import {vectorOlStyle} from '../src/workbench/vectorOlStyle.mjs';
import {vectorSpecs} from '../src/workbench/globeLayers.mjs';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';
const fc=values=>({type:'FeatureCollection',features:values.map((value,index)=>({type:'Feature',properties:{value},geometry:{type:'Point',coordinates:[110+index*.01,30]}}))});
const settings={field:'value',method:'equal_interval',classes:4,palette:'blues',missing_color:'#aabbcc'};
test('inclusive intervals handle negatives, zero and mixed values without coercion or mutation',()=>{
 const collection=fc([-10,0,10,20,30,null,'20',true]),before=JSON.stringify(collection),model=graduatedModel(collection,settings);
 assert.deepEqual(model.breaks,[0,10,20,30]);assert.deepEqual(model.counts,[2,1,1,1]);assert.equal(model.missing,3);
 assert.equal(classifiedColor(model,0),model.colors[0]);assert.equal(classifiedColor(model,'20'),'#aabbcc');assert.equal(JSON.stringify(collection),before);
 assert.deepEqual(numericVectorFields(collection),[{name:'value',count:5}]);
});
test('R-7 quantiles merge repeated boundaries and constant fields form one usable class',()=>{
 const tied=graduatedModel(fc([0,0,0,10,20]),{...settings,method:'quantile'});
 assert.deepEqual(tied.breaks,[0,10,20]);assert.deepEqual(tied.counts,[3,1,1]);
 const constant=graduatedModel(fc([5,5,5]),settings);assert.deepEqual(constant.breaks,[5]);assert.deepEqual(constant.counts,[3]);
 assert.throws(()=>graduatedModel(fc([null,true,'1']),settings),/没有可用数值/);
});
test('2D feature styles and 3D expressions use the same model and explicit missing color',()=>{
 const collection=fc([0,10,null]),model=graduatedModel(collection,settings),item={style:{color:'#000000',outline:'#112233',width:1,classification:settings}};
 const style=vectorOlStyle(item,collection),features=new GeoJSON().readFeatures(collection);
 assert.equal(style(features[0]).getFill().getColor(),classifiedColor(model,0));assert.equal(style(features[2]).getFill().getColor(),'#aabbcc');
 assert.equal(style(features[0]),style(features[0]));
 const specs=vectorSpecs('source',item.style,model);assert.deepEqual(specs[0].paint['fill-color'],classificationExpression(model));assert.deepEqual(specs[2].paint['circle-color'],classificationExpression(model));
});
test('editor exposes numeric fields, changes settings immediately and restores single color',async t=>{
 const Editor=await compileComponent(new URL('../src/workbench/VectorStyleEditor.tsx',import.meta.url),'VectorStyleEditor'),v=await domHarness();t.after(()=>v.cleanup());
 const changes=[],value={color:'#336699',opacity:.7,outline:'#001122',width:1,classification:settings};
 await v.render(React.createElement(Editor,{geojson:fc([0,0,0,10,20,null]),value,onChange:patch=>changes.push(patch)}));
 assert.match(v.container.querySelector('[aria-label="矢量分级图例"]').textContent,/5 个数值/);
 const method=v.container.querySelector('[aria-label="矢量分级方法"]');method.value='quantile';await v.event(method,new v.window.Event('change',{bubbles:true}));assert.equal(changes.at(-1).classification.method,'quantile');
 const mode=v.container.querySelector('[aria-label="矢量显示方式"]');mode.value='single';await v.event(mode,new v.window.Event('change',{bubbles:true}));assert.deepEqual(changes.at(-1),{classification:null});
});
