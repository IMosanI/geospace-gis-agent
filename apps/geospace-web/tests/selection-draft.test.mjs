import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent,domHarness,React} from '../../../packages/gis-core/tests/helpers/react-dom.mjs';
const markdown={name:'markdown-view',setup(build){build.onResolve({filter:/^(react-markdown|remark-gfm)$/},args=>({path:args.path,namespace:'markdown'}));build.onLoad({filter:/.*/,namespace:'markdown'},()=>({contents:'export default function Markdown(){return null}'}));}};
const Assistant=await compileComponent(new URL('../src/StandaloneAssistant.tsx',import.meta.url),'StandaloneAssistant',[markdown]);
test('map selection reaches standalone draft once without sending a model request',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const previous=globalThis.EventSource;globalThis.EventSource=class{close(){}};t.after(()=>globalThis.EventSource=previous);v.window.HTMLElement.prototype.scrollIntoView=function(){};
 localStorage.setItem('geospace:chat:p',JSON.stringify({text:'Existing question',references:[]}));
 const props={project:{id:'p'},agentDraft:{id:'selection-1',text:'Feature version v1'}};
 await v.render(React.createElement(Assistant,props));assert.equal(v.container.querySelector('textarea').value,'Existing question\n\nFeature version v1');
 await v.render(React.createElement(Assistant,{...props}));assert.equal(v.container.querySelector('textarea').value,'Existing question\n\nFeature version v1');
});
