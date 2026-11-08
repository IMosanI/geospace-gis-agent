import test from 'node:test';
import assert from 'node:assert/strict';
import {createAdaptivePoll,POLL_DELAYS} from '../src/workbench/adaptivePoll.mjs';
function timers(){let id=0;const scheduled=new Map();return {scheduled,schedule(fn,ms){const key=++id;scheduled.set(key,{fn,ms});return key;},cancel(key){scheduled.delete(key);},async fire(){const [key,task]=scheduled.entries().next().value;scheduled.delete(key);await task.fn();}};}
test('idle and background intervals reduce requests, and activity restores fast polling',async()=>{
 const clock=timers();let mode='idle',calls=0;
 const poll=createAdaptivePoll({...clock,run:async()=>{calls++;},delay:()=>POLL_DELAYS[mode]});
 assert.equal([...clock.scheduled.values()][0].ms,10000);
 await clock.fire();mode='active';await clock.fire();assert.equal([...clock.scheduled.values()][0].ms,1500);
 mode='hidden';poll.reschedule();assert.equal([...clock.scheduled.values()][0].ms,30000);
 poll.wake();await Promise.resolve();assert.equal(calls,3);poll.stop();assert.equal(clock.scheduled.size,0);
});
test('slow work never overlaps; repeated wakeups coalesce and stopping discards the pending wake',async()=>{
 const clock=timers();let finish,calls=0;
 const poll=createAdaptivePoll({...clock,delay:()=>10000,run:()=>{calls++;return new Promise(resolve=>{finish=resolve;});}});
 const running=clock.fire();poll.wake();poll.wake();assert.equal(calls,1);
 finish();await running;assert.equal([...clock.scheduled.values()][0].ms,0);
 const second=clock.fire();assert.equal(calls,2);poll.wake();poll.stop();finish();await second;assert.equal(clock.scheduled.size,0);
});
test('an unsuccessful refresh still schedules a later retry',async()=>{
 const clock=timers();let calls=0;
 const poll=createAdaptivePoll({...clock,delay:()=>10000,run:async()=>{if(++calls===1)throw new Error('offline');}});
 await clock.fire();await clock.fire();assert.equal(calls,2);poll.stop();
});
