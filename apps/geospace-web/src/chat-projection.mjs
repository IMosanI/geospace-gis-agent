import {randomUUID} from 'node:crypto';

export function createChatProjection(metadata,{limit=512}={}){
  const epoch=randomUUID(),rows=new Map(),calls=new Map(),history=[];
  let revision=0,partial='',status=metadata.status,error=null,pending_question=metadata.pending_question??null;
  const cursor=()=>epoch+':'+revision;
  function commit(ops){if(!ops.length)return;history.push({revision:++revision,ops});if(history.length>limit)history.shift();}
  const plain=value=>typeof value==='string'?value:(value||[]).filter(item=>item.type==='text').map(item=>item.text).join('\n');
  function event(event){
    const d=event.data;let row;
    if(event.type==='request/context'&&d.model===metadata.model&&d.provider===metadata.provider){
      const resolvedWindow=d.contextWindow??null;
      metadata.resolvedWindow=resolvedWindow;
      commit([{kind:'state',value:{resolvedWindow}}]);
    }
    if(event.type==='assistant/message'){
      const u=d.usage;
      const lastTokens=Number.isSafeInteger(u?.inputTokens)&&u.inputTokens>0
        ?u.inputTokens+(u.cacheReadTokens||0)+(u.cacheWriteTokens||0)+(u.outputTokens||0):null;
      metadata.lastTokens=lastTokens;
      commit([{kind:'state',value:{lastTokens}}]);
    }
    if(event.type==='user/message'&&d.source?.kind==='user')row={id:event.seq,role:'user',text:plain(d.content)};
    if(event.type==='assistant/message'){const text=plain(d.message.content);if(text)row={id:event.seq,role:'assistant',text,interrupted:!!d.interrupted};}
    if(event.type==='tool/call'){row={id:event.seq,role:'tool',name:d.name,status:'running'};calls.set(d.callId,event.seq);}
    if(event.type==='tool/result'){
      const id=calls.get(d.message.toolCallId),old=rows.get(id);
      if(old)row={...old,status:d.message.isError?'failed':'done',result:plain(d.message.content)};
    }
    if(event.type==='turn/end'&&d.reason.kind!=='completed')row={id:event.seq,role:'notice',text:d.reason.kind==='aborted'?'已停止助手。已提交的 GIS 任务请在任务列表单独取消。':d.reason.kind==='error'?'模型调用失败：'+d.reason.error.message:'本轮已结束：'+d.reason.kind};
    if(row){rows.set(row.id,row);commit([{kind:'message',row}]);}
  }
  return {event,
    seed(events){for(const value of events)event(value);},
    state(value){
      const changed={};
      if(value.status!==undefined&&value.status!==status){status=value.status;changed.status=status;}
      if('error' in value&&value.error!==error){error=value.error;changed.error=error;}
      if('pending_question' in value&&JSON.stringify(value.pending_question??null)!==JSON.stringify(pending_question)){pending_question=value.pending_question??null;changed.pending_question=pending_question;}
      if(('model' in value&&value.model!==metadata.model)||('provider' in value&&value.provider!==metadata.provider)){
        metadata.lastTokens=changed.lastTokens=null;
        metadata.resolvedWindow=changed.resolvedWindow=null;
      }
      if('contextWindow' in value&&value.contextWindow!==metadata.contextWindow)metadata.resolvedWindow=changed.resolvedWindow=null;
      for(const key of ['provider','model','configured','contextWindow','nativeWindow','maxTokens','reasoningEffort','modelEditable']){
        if(key in value&&value[key]!==metadata[key])metadata[key]=changed[key]=value[key];
      }
      if(Object.keys(changed).length)commit([{kind:'state',value:changed}]);
    },
    append(text){if(text){partial+=text;commit([{kind:'append',text}]);}},
    clearPartial(){if(partial){partial='';commit([{kind:'partial',text:''}]);}},
    snapshot(){return {kind:'snapshot',cursor:cursor(),...metadata,status,error,pending_question,partial,messages:[...rows.values()]};},
    update(after){
      const [prefix,offset]=String(after||'').split(':'),from=Number(offset);
      if(prefix!==epoch||!Number.isSafeInteger(from)||from<0||from>revision||from<(history[0]?.revision??revision+1)-1)return this.snapshot();
      if(from===revision)return null;
      return {kind:'delta',project_id:metadata.project_id,session_id:metadata.session_id,base:after,cursor:cursor(),ops:history.filter(change=>change.revision>from).flatMap(change=>change.ops)};
    }
  };
}
