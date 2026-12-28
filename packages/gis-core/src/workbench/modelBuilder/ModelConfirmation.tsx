import React,{useEffect,useId,useRef} from 'react';
export function ModelConfirmation({message,title='确认模型操作',confirmLabel='继续',onConfirm,onCancel}:{message:string;title?:string;confirmLabel?:string;onConfirm:()=>void;onCancel:()=>void}){
 const dialog=useRef<HTMLDialogElement>(null),cancel=useRef<HTMLButtonElement>(null);
 const titleId=useId();
 useEffect(()=>{const element=dialog.current;element?.showModal();cancel.current?.focus();return()=>element?.close();},[]);
 return <dialog ref={dialog} className="gs-model-confirm" aria-labelledby={titleId} onCancel={event=>{event.preventDefault();onCancel();}}><form onSubmit={event=>{event.preventDefault();onConfirm();}}><h2 id={titleId}>{title}</h2><p>{message}</p><footer><button ref={cancel} type="button" onClick={onCancel}>取消</button><button className="gs-primary" type="submit">{confirmLabel}</button></footer></form></dialog>;
}
