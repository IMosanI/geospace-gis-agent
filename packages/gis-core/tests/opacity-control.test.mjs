import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent, domHarness, React} from './helpers/react-dom.mjs';

const collection={type:'FeatureCollection',features:[]};
for (const [file, name, kind, props] of [
  ['VectorStyleEditor.tsx','VectorStyleEditor','矢量',{geojson:collection}],
  ['RasterStyleEditor.tsx','RasterStyleEditor','栅格',{descriptor:{count:1,bands:[{index:1,name:'Band 1'}]}}],
  ['WmsDialog.tsx','WmsStyleEditor','WMS',{descriptor:{layer_name:'demo',styles:[]}}],
]) {
  const Editor=await compileComponent(new URL('../src/workbench/'+file,import.meta.url),name);
  test(kind+' opacity accepts 0, 99 and 100 percent, and restores saved endpoint values',async t=>{
    const v=await domHarness();t.after(()=>v.cleanup());const patches=[];
    function Harness(){const [style,setStyle]=React.useState({opacity:.7,color:'#336699',outline:'#112233',width:1});return React.createElement(Editor,{...props,value:name==='RasterStyleEditor'?null:style,opacity:style.opacity,onChange:patch=>{patches.push(patch);setStyle(old=>({...old,...patch}));}});}
    await v.render(React.createElement(Harness));
    const slider=v.container.querySelector('input[type=range]'),number=v.container.querySelector('[aria-label="'+kind+'不透明度百分比"]');
    assert.equal(slider.max,'100');assert.equal(slider.value,'70');
    for(const percent of ['99','100','0']){
      await v.setInput(slider,percent);assert.equal(patches.at(-1).opacity,Number(percent)/100);assert.equal(number.value,percent);
    }
    await v.setInput(number,'100');assert.equal(patches.at(-1).opacity,1);assert.equal(slider.value,'100');
    const count=patches.length;await v.setInput(number,'');assert.equal(patches.length,count);
    await v.setInput(number,'101');assert.equal(patches.length,count);
    await v.setInput(number,'0');assert.equal(patches.at(-1).opacity,0);
    await v.render(null);
    await v.render(React.createElement(Editor,{...props,value:name==='RasterStyleEditor'?null:{opacity:1,color:'#336699',outline:'#112233',width:1},opacity:1,onChange(){}}));
    assert.equal(v.container.querySelector('input[type=range]').value,'100');
    assert.match(v.container.textContent,/100% 完全不透明/);
  });
}
