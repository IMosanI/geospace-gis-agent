import {useEffect,useRef} from 'react';
import {createAdaptivePoll,POLL_DELAYS} from './adaptivePoll.mjs';

export function useAdaptivePoll(key:string|undefined,run:()=>Promise<unknown>,active=false,onWake?:()=>Promise<unknown>) {
  const latest=useRef({run,active,onWake});latest.current={run,active,onWake};
  const poll=useRef<ReturnType<typeof createAdaptivePoll>|null>(null);
  useEffect(()=>{
    if(!key)return;
    const owner=createAdaptivePoll({run:()=>latest.current.run(),delay:()=>document.hidden?POLL_DELAYS.hidden:latest.current.active?POLL_DELAYS.active:POLL_DELAYS.idle});
    poll.current=owner;
    const focus=()=>{if(!document.hidden){if(latest.current.onWake)void latest.current.onWake();else owner.wake();}};
    const visibility=()=>document.hidden?owner.reschedule():focus();
    window.addEventListener('focus',focus);window.addEventListener('online',focus);document.addEventListener('visibilitychange',visibility);
    return()=>{owner.stop();poll.current=null;window.removeEventListener('focus',focus);window.removeEventListener('online',focus);document.removeEventListener('visibilitychange',visibility);};
  },[key]);
  useEffect(()=>{if(active)poll.current?.wake();else poll.current?.reschedule();},[active]);
}
