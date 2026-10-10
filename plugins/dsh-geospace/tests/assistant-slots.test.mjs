import test from 'node:test';
import assert from 'node:assert/strict';
import {SlotCore} from '@deepseek-ai/dsh-client-ui-slots';
import {registerAssistantSlots} from '../src/assistantSlots.mjs';
test('the published DSH SlotCore accepts an owned strict-session seat without shadowing native conversation slots',()=>{
 const core=new SlotCore(),dispose=[];core.register({name:'root',children:{main:{kind:'keyed',scope:'root'},'sidebar.panellist':{kind:'list',scope:'root'}}},()=>null);
 core.registerFactory({name:'conversation.content',scope:'session-maybe',children:{'conversation.session':{kind:'single',scope:'session'}}},()=>null);
 const native=core.factory('conversation.content');core.register({name:'conversation.session'},()=>null);
 const ctx={slots:{inject:(_key,install)=>dispose.push(install()),register:(options,component)=>core.register(options,component)}};
 registerAssistantSlots(ctx,()=>null,()=>null,()=>null);
 assert.deepEqual(core.spec('geospace.assistant'),{kind:'single',scope:'session'});assert.equal(core.entriesOfSlot('geospace.assistant').length,1);
 assert.equal(core.factory('conversation.content'),native);assert.equal(core.entriesOfSlot('conversation.session').length,1);assert.equal(core.entriesOfSlot('main')[0].options.key,'geospace');
 for(const cleanup of dispose.reverse())cleanup();assert.equal(core.entriesOfSlot('main').length,0);assert.equal(core.spec('geospace.assistant'),undefined);assert.equal(core.factory('conversation.content'),native);
});
