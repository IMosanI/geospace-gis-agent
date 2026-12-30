import test from 'node:test';
import assert from 'node:assert/strict';
import {draft, readTable, panel} from '../src/workbench/figureSpec.ts';

test('preserve zeros and missing rows across aligned scatter coordinates',()=>{
  const d=draft(readTable('site,x,y\na,0,4\nb,3,\nc,,5'));
  const spec=panel({...d,kind:'scatter',fields:['y'],x:'x'});
  assert.deepEqual(spec.x,[0,3,null]);
  assert.deepEqual(spec.series,[[4,null,5]]);
  assert.deepEqual(spec.labels,['a','b','c']);
});

test('reject ambiguous pasted columns and maps without an artifact',()=>{
  assert.throws(()=>readTable('x,x\n1,2'));
  assert.throws(()=>readTable('x,y\n1'));
  assert.throws(()=>panel({...draft(readTable('x\n0')),kind:'map'}));
});
