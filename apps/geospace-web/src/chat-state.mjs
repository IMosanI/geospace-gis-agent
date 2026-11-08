export function applyChatUpdate(state,update){
  if(update.kind==='snapshot'){
    if(state?.session_id===update.session_id&&sameEpoch(state.cursor,update.cursor)&&revision(update.cursor)<revision(state.cursor))return state;
    return update;
  }
  if(update.kind!=='delta'||!state||state.session_id!==update.session_id||!sameEpoch(state.cursor,update.cursor))return null;
  if(revision(update.cursor)<=revision(state.cursor))return state;
  if(update.base!==state.cursor)return null;
  let next={...state,cursor:update.cursor},messages=state.messages;
  for(const op of update.ops){
    if(op.kind==='message'){
      if(messages===state.messages)messages=[...messages];
      const index=messages.findIndex(row=>row.id===op.row.id);
      if(index<0)messages.push(op.row);else messages[index]=op.row;
    }else if(op.kind==='append')next.partial+=op.text;
    else if(op.kind==='partial')next.partial=op.text;
    else if(op.kind==='state')Object.assign(next,op.value);
  }
  next.messages=messages;return next;
}
const revision=cursor=>Number(cursor?.split(':').at(-1));
const sameEpoch=(left,right)=>left?.split(':')[0]===right?.split(':')[0];
