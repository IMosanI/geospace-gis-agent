import test from "node:test";
import assert from "node:assert/strict";
import {act,compileComponent,domHarness,React} from "./helpers/react-dom.mjs";
const RasterStyleEditor=await compileComponent(new URL("../src/workbench/RasterStyleEditor.tsx",import.meta.url),"RasterStyleEditor");
async function editor(t,count=1){
 const view=await domHarness();t.after(()=>view.cleanup());const patches=[];
 const descriptor={id:"raster-test",count,bands:Array.from({length:count},(_,i)=>({index:i+1,name:"Band "+(i+1),unit:"m",minimum:0,maximum:100}))};
 function Harness(){const [style,setStyle]=React.useState({raster:null,opacity:1});return React.createElement(RasterStyleEditor,{descriptor,value:style.raster,opacity:style.opacity,onChange:patch=>{patches.push(patch);setStyle(old=>({...old,...patch}));}});}
 await view.render(React.createElement(Harness));
 async function select(label,value){const field=[...view.container.querySelectorAll("select")].find(element=>element.getAttribute("aria-label")===label);await act(async()=>{field.value=value;field.dispatchEvent(new view.window.Event("change",{bubbles:true}));});}
 return {...view,patches,select};
}
test("editor preserves original result until explicit choice and one-band raster cannot choose RGB",async t=>{
 const view=await editor(t);assert.deepEqual(view.patches,[]);
 const mode=view.container.querySelector("[aria-label=栅格显示模式]");
 assert.equal(mode.value,"original");assert.equal(mode.selectedOptions[0].text,"原始波段");assert.equal([...mode.options].find(option=>option.value==="rgb").disabled,true);
 await view.select("栅格显示模式","single");
 const band=view.container.querySelector("[aria-label=显示波段]");
 assert.equal(band.options.length,1);assert.equal(view.patches.at(-1).raster.band,1);
 await view.select("栅格色带","terrain");assert.equal(view.patches.at(-1).raster.palette,"terrain");
 await view.select("栅格显示模式","original");assert.equal(view.patches.at(-1).raster,null);
});
test("editor exposes actual RGB channel combinations and validates manual range before emitting",async t=>{
 const view=await editor(t,4);
 await view.select("栅格显示模式","rgb");assert.equal(view.patches.at(-1).raster.blue,3);
 await view.select("红色通道","4");assert.equal(view.patches.at(-1).raster.red,4);
 await view.select("栅格拉伸","manual");
 const lower=view.container.querySelector("[aria-label=栅格拉伸下限]"),upper=view.container.querySelector("[aria-label=栅格拉伸上限]");
 await view.setInput(lower,"200");await view.setInput(upper,"100");
 const prior=view.patches.length;
 await view.click([...view.container.querySelectorAll("button")].find(button=>button.textContent==="应用范围"));
 assert.equal(view.patches.length,prior);assert.match(view.container.querySelector("[role=alert]").textContent,/下限/);
 await view.setInput(lower,"10");await view.setInput(upper,"90");
 await view.click([...view.container.querySelectorAll("button")].find(button=>button.textContent==="应用范围"));
 assert.equal(view.patches.at(-1).raster.minimum,10);assert.equal(view.patches.at(-1).raster.maximum,90);
});
