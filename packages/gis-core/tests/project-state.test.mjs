import test from 'node:test';
import assert from 'node:assert/strict';
import {mayApplyProject} from '../src/workbench/projectState.mjs';
test('late view response cannot regress a raster style persisted at a newer project revision',()=>{
 const view={id:'p',revision:11},style={id:'p',revision:12};assert.equal(mayApplyProject(view,'p',style),false);assert.equal(mayApplyProject(style,'p',view),true);
 assert.equal(mayApplyProject(style,'p',style),true);
});
test('switching projects never accepts a stale response from the previous workspace',()=>{
 assert.equal(mayApplyProject({id:'previous',revision:100},'next',{id:'next',revision:1}),false);
 assert.equal(mayApplyProject({id:'next',revision:1},'next',null),true);
 for(const input of [null,{}, {id:'p',revision:1.5}])assert.equal(mayApplyProject(input,'p',null),false);
});
