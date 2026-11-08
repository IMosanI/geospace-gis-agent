import test from 'node:test';
import assert from 'node:assert/strict';
import {stepStatus} from '../src/workbench/modelBuilder/runState.mjs';
test('model steps distinguish dependency, concurrency, browser and service waits from execution',()=>{
 const labels=['dependencies','capacity','browser','service'].map(waiting_reason=>stepStatus({status:'queued',waiting_reason}));
 assert.equal(new Set(labels).size,4);
 assert.match(labels[2],/浏览器.*确认/);assert.match(labels[3],/GIS 服务/);
 assert.equal(stepStatus({status:'running',waiting_reason:null}),'执行中');assert.equal(stepStatus({status:'failed'}),'失败');
});
