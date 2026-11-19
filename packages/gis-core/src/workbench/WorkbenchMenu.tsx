import React,{useEffect,useRef} from 'react';
export function WorkbenchMenu({label,accessibleLabel,requestOpen,children}:{label:string;accessibleLabel?:string;requestOpen?:number;children:React.ReactNode}) {
 const element=useRef<HTMLDetailsElement>(null);
 useEffect(()=>{
  if(requestOpen&&element.current){element.current.open=true;element.current.querySelector('summary')?.focus();}
 },[requestOpen]);
 useEffect(()=>{
  const outside=(event:PointerEvent)=>{if(element.current&&!element.current.contains(event.target as Node))element.current.open=false;};
  const escape=(event:KeyboardEvent)=>{if(event.key==='Escape'&&element.current?.open){element.current.open=false;element.current.querySelector('summary')?.focus();}};
  document.addEventListener('pointerdown',outside);document.addEventListener('keydown',escape);
  return()=>{document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',escape);};
 },[]);
 return <details className="gs-menu" ref={element} onToggle={event=>{if(event.currentTarget.open)event.currentTarget.parentElement?.querySelectorAll<HTMLDetailsElement>("details.gs-menu").forEach(other=>{if(other!==event.currentTarget)other.open=false;});}}><summary aria-label={accessibleLabel}>{label}</summary><div className="gs-menu-panel" onClick={event=>{const button=(event.target as HTMLElement).closest('button');if(button&&!button.disabled&&element.current)element.current.open=false;}}>{children}</div></details>;
}
