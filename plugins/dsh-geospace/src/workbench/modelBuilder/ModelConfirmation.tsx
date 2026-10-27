import React,{useEffect,useRef} from 'react';
export function ModelConfirmation({message,onConfirm,onCancel}:{message:string;onConfirm:()=>void;onCancel:()=>void}){
 const dialog=useRef<HTMLDialogElement>(null),cancel=useRef<HTMLButtonElement>(null);
 useEffect(()=>{dialog.current?.showModal();cancel.current?.focus();return()=>dialog.current?.close();},[]);
 return <dialog ref={dialog} className="gs-model-confirm" aria-labelledby="gs-model-confirm-title" onCancel={event=>{event.preventDefault();onCancel();}}><form onSubmit={event=>{event.preventDefault();onConfirm();}}><h2 id="gs-model-confirm-title">确认模型操作</h2><p>{message}</p><footer><button ref={cancel} type="button" onClick={onCancel}>取消</button><button className="gs-primary" type="submit">继续</button></footer></form></dialog>;
}
