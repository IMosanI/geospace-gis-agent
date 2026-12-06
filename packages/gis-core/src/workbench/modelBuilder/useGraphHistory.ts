import {useRef,useState} from 'react';

const MAX_HISTORY = 50;
const COALESCE_WINDOW_MS = 650;

export function useGraphHistory(initial:()=>any){
  const [state,setState]=useState(()=>({graph:initial(),past:[] as any[],future:[] as any[]}));
  const current=useRef(state);
  const lastCoalesce=useRef<{key:string;at:number}|null>(null);

  function update(next:typeof state){current.current=next;setState(next);}

  function setGraph(change:any,options?:{coalesce?:string}){
    const {graph,past}=current.current;
    const next=typeof change==='function'?change(graph):change;
    if(next===graph)return;
    const now=Date.now();
    const key=options?.coalesce;
    if(key&&lastCoalesce.current&&lastCoalesce.current.key===key&&now-lastCoalesce.current.at<COALESCE_WINDOW_MS&&past.length){
      lastCoalesce.current={key,at:now};
      update({graph:next,past,future:[]});
      return;
    }
    lastCoalesce.current=key?{key,at:now}:null;
    update({graph:next,past:[...past.slice(-(MAX_HISTORY-1)),graph],future:[]});
  }

  function replaceGraph(graph:any,reset=false){
    const {past,future}=current.current;
    lastCoalesce.current=null;
    update({graph,past:reset?[]:past,future:reset?[]:future});
  }

  function undo(){
    const {graph,past,future}=current.current;
    lastCoalesce.current=null;
    if(past.length)update({graph:past.at(-1),past:past.slice(0,-1),future:[graph,...future]});
  }

  function redo(){
    const {graph,past,future}=current.current;
    lastCoalesce.current=null;
    if(future.length)update({graph:future[0],past:[...past,graph],future:future.slice(1)});
  }

  return {graph:state.graph,setGraph,replaceGraph,undo,redo,canUndo:Boolean(state.past.length),canRedo:Boolean(state.future.length)};
}
