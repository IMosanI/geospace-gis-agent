import {useEffect,useRef,useState} from 'react';
import {loadPanelLayout,savePanelLayout} from './panelLayout.mjs';

export function useWorkbenchLayout(){
  const [layout,setLayout]=useState(()=>loadPanelLayout()),[viewportSize,setViewportSize]=useState({width:1000,height:600});
  const viewport=useRef<HTMLDivElement>(null);
  useEffect(()=>{
    const timer=setTimeout(()=>savePanelLayout(layout),150);
    return ()=>clearTimeout(timer);
  },[layout]);
  useEffect(()=>{
    const element=viewport.current;if(!element)return;
    const measure=()=>setViewportSize({width:element.clientWidth,height:element.clientHeight});measure();
    const observer=new ResizeObserver(measure);observer.observe(element);return()=>observer.disconnect();
  },[]);
  const layoutValue=(key:string,value:unknown)=>setLayout((old:any)=>({...old,[key]:value}));
  const setTable=(value:any)=>setLayout((old:any)=>({...old,tableVisible:typeof value==='function'?value(old.tableVisible):value}));
  return {layout,setLayout,viewportSize,viewport,table:layout.tableVisible,setTable,layoutValue};
}
