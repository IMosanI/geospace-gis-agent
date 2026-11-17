import {useEffect,useRef,useState} from 'react';
import {api} from './api.ts';

export function useAttributeEditing({projectId,layer,enabled,editing,onApplied,onStart,onFinished}:any){
 const [history,setHistory]=useState<any>(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const identity=projectId+':'+layer?.id,resourceKey=JSON.stringify(layer?.resource),current=useRef(identity),epoch=useRef(0),flight=useRef(false),retry=useRef<any>(null);
 current.current=identity;
 useEffect(()=>{epoch.current++;setError('');setHistory(null);setBusy(false);retry.current=null;},[identity]);
 useEffect(()=>{
  const controller=new AbortController();setHistory(null);
  if(enabled&&layer)api('GET','/v1/projects/'+projectId+'/layers/'+layer.id+'/attribute-history',undefined,controller.signal).then(value=>{if(!controller.signal.aborted)setHistory(value);}).catch(reason=>{if(!controller.signal.aborted)setError(reason.message);});
  return()=>controller.abort();
 },[identity,resourceKey,enabled]);
 useEffect(()=>()=>{epoch.current++;},[]);
 async function apply(operation:any){
  if(!enabled||editing||flight.current||!layer)throw new Error('当前不能编辑属性');
  const token=epoch.current,origin=identity,body={...operation,expected_resource:layer.resource},fingerprint=JSON.stringify(body);
  if(retry.current?.fingerprint!==fingerprint)retry.current={fingerprint,key:crypto.randomUUID()};
  flight.current=true;setBusy(true);setError('');const selectionToken=onStart?.(projectId,layer.id,layer.resource);
  try{
   const receipt=await api('POST','/v1/projects/'+projectId+'/layers/'+layer.id+'/attributes',{...body,request_key:retry.current.key});
   if(current.current!==origin||epoch.current!==token)return;
   setHistory(receipt.history);await onApplied(receipt);return receipt;
  }catch(reason:any){if(current.current===origin&&epoch.current===token)setError(reason.message);throw reason;}
  finally{onFinished?.(selectionToken);flight.current=false;if(current.current===origin&&epoch.current===token)setBusy(false);}
 }
 const ready=history&&JSON.stringify(history.resource)===resourceKey;
 return {busy,error,history:ready?history:null,apply,undo:()=>apply({operation:'undo'}),redo:()=>apply({operation:'redo'})};
}
