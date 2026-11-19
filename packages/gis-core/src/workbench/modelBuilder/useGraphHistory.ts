import {useRef,useState} from 'react';

export function useGraphHistory(initial:()=>any){
  const [state,setState]=useState(()=>({graph:initial(),past:[] as any[],future:[] as any[]}));
  const current=useRef(state);
  function update(next:typeof state){current.current=next;setState(next);}
  function setGraph(change:any){
    const {graph,past}=current.current;
    const next=typeof change==='function'?change(graph):change;
    if(next!==graph)update({graph:next,past:[...past.slice(-19),graph],future:[]});
  }
  function replaceGraph(graph:any,reset=false){
    const {past,future}=current.current;
    update({graph,past:reset?[]:past,future:reset?[]:future});
  }
  function undo(){
    const {graph,past,future}=current.current;
    if(past.length)update({graph:past.at(-1),past:past.slice(0,-1),future:[graph,...future]});
  }
  function redo(){
    const {graph,past,future}=current.current;
    if(future.length)update({graph:future[0],past:[...past,graph],future:future.slice(1)});
  }
  return {graph:state.graph,setGraph,replaceGraph,undo,redo,canUndo:Boolean(state.past.length),canRedo:Boolean(state.future.length)};
}
