import test from 'node:test';
import assert from 'node:assert/strict';
import {allowInPlan} from '../src/agent-policy.mjs';

test('vector imports are blocked in plan mode',()=>{
 for(const action of ['search','preview'])assert.equal(allowInPlan('gis_vector',{action}),true);
 for(const action of ['import','execute',undefined])assert.equal(allowInPlan('gis_vector',{action}),false);
});
