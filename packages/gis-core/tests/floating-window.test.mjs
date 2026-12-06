
import test from "node:test";
import assert from "node:assert/strict";
import { compileComponent, domHarness, React } from "./helpers/react-dom.mjs";
import { clampWindow, keyboardWindowDelta } from "../src/workbench/floatingWindow.mjs";
const useFloatingWindow = await compileComponent(new URL("../src/workbench/useFloatingWindow.tsx", import.meta.url), "useFloatingWindow");
test("bounds include all edges and oversized windows stay at the visible origin", () => {
  assert.deepEqual(clampWindow(999,-90,200,100,{left:20,top:30,right:420,bottom:330}),{x:220,y:30});
  assert.deepEqual(clampWindow(40,50,600,500,{left:20,top:30,right:420,bottom:330}),{x:20,y:30});
  assert.deepEqual(keyboardWindowDelta("ArrowDown",true),[0,40]);
  assert.equal(keyboardWindowDelta("Enter"),null);
});
test("title dragging ignores controls, matches pointer ID, clamps, cancels and supports keyboard", async t => {
  const view=await domHarness(); t.after(()=>view.cleanup());
  function Window() {
    const ref=React.useRef(null), props=useFloatingWindow(ref);
    return React.createElement("section",{ref},React.createElement("header",props,"Window",React.createElement("button",null,"Close")));
  }
  await view.render(React.createElement(Window));
  const section=view.container.querySelector("section"), header=section.querySelector("header"), button=header.querySelector("button");
  Object.defineProperties(view.container,{clientWidth:{value:500,configurable:true},clientHeight:{value:400,configurable:true}});
  section.getBoundingClientRect=()=>({left:parseFloat(section.style.left)||20,top:parseFloat(section.style.top)||30,width:200,height:100});
  const pointer=async(target,type,id,x,y)=> {
    const e=new view.window.MouseEvent(type,{bubbles:true,cancelable:true,clientX:x,clientY:y,button:0});
    Object.defineProperty(e,"pointerId",{value:id}); await view.event(target,e);
  };
  await pointer(button,"pointerdown",1,20,30);
  assert.equal(header.hasPointerCapture(1),false);
  await pointer(header,"pointerdown",1,20,30);
  assert.equal(header.hasPointerCapture(1),true);
  await pointer(header,"pointermove",2,999,999);
  assert.equal(section.style.left,"20px");
  await pointer(header,"pointermove",1,999,999);
  assert.equal(section.style.left,"300px"); assert.equal(section.style.top,"300px");
  await pointer(header,"pointercancel",1,999,999);
  assert.equal(header.hasPointerCapture(1),false);
  await pointer(header,"pointermove",1,0,0);
  assert.equal(section.style.left,"300px");
  await view.event(header,new view.window.KeyboardEvent("keydown",{key:"ArrowLeft",shiftKey:true,bubbles:true,cancelable:true}));
  assert.equal(section.style.left,"260px");
  Object.defineProperty(view.container,"clientWidth",{value:240,configurable:true});
  await view.event(view.window,new view.window.Event("resize"));
  assert.equal(section.style.left,"40px"); assert.equal(section.style.maxWidth,"240px");
  await pointer(header,"pointerdown",4,40,40);
  await view.render(null);
  assert.equal(header.hasPointerCapture(4),false);
});

test("native top-layer dialogs keep viewport coordinates inside the GIS workbench", async t => {
 const view=await domHarness(); t.after(()=>view.cleanup());
 function NativeWindow(){
  const ref=React.useRef(null),props=useFloatingWindow(ref);
  React.useEffect(()=>{ref.current.showModal();},[]);
  return React.createElement("div",{className:"gs-workbench"},React.createElement("dialog",{ref},React.createElement("header",props,"Native")));
 }
 await view.render(React.createElement(NativeWindow));
 const area=view.container.querySelector(".gs-workbench"),dialog=view.container.querySelector("dialog"),header=dialog.querySelector("header");
 area.getBoundingClientRect=()=>({left:120,top:60,right:720,bottom:460});
 dialog.getBoundingClientRect=()=>({left:parseFloat(dialog.style.left)||300,top:parseFloat(dialog.style.top)||120,width:250,height:150});
 await view.event(header,new view.window.KeyboardEvent("keydown",{key:"ArrowLeft",shiftKey:true,bubbles:true,cancelable:true}));
 assert.equal(dialog.style.left,"260px"); assert.equal(dialog.style.margin,"0px"); assert.equal(dialog.style.right,"auto");
 for(let i=0;i<20;i++) await view.event(header,new view.window.KeyboardEvent("keydown",{key:"ArrowRight",shiftKey:true,bubbles:true,cancelable:true}));
 assert.equal(dialog.style.left,"470px");
});

test("right-docked tools disable floating positioning and clear stale inline coordinates", async t => {
 const view=await domHarness(); t.after(()=>view.cleanup());
 function Switchable({docked}) {
  const ref=React.useRef(null), props=useFloatingWindow(ref, docked);
  return React.createElement("section",{ref,"data-workspace-panel":docked||undefined},React.createElement("header",props,"Tool"));
 }
 await view.render(React.createElement(Switchable,{docked:false}));
 const section=view.container.querySelector("section"), header=section.querySelector("header");
 Object.defineProperties(view.container,{clientWidth:{value:500,configurable:true},clientHeight:{value:400,configurable:true}});
 section.getBoundingClientRect=()=>({left:parseFloat(section.style.left)||80,top:parseFloat(section.style.top)||40,width:200,height:100});
 await view.event(header,new view.window.KeyboardEvent("keydown",{key:"ArrowRight",shiftKey:true,bubbles:true,cancelable:true}));
 assert.equal(section.style.left,"120px");
 assert.equal(section.classList.contains("gs-floating-window"),true);
 await view.render(React.createElement(Switchable,{docked:true}));
 assert.equal(section.style.left,"");
 assert.equal(section.style.top,"");
 assert.equal(section.classList.contains("gs-floating-window"),false);
 assert.equal(header.classList.contains("gs-floating-header"),false);
});
