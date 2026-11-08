export const POLL_DELAYS = {active:1500, idle:10000, hidden:30000};

// Schedule after completion: slow requests never overlap or pile up ticks.
export function createAdaptivePoll({run,delay,schedule=setTimeout,cancel=clearTimeout}) {
  let timer, stopped=false, running=false, again=false;
  function plan(ms=delay()) {cancel(timer);if(!stopped)timer=schedule(tick,ms);}
  async function tick(){
    if(stopped)return;
    if(running){again=true;return;}
    running=true;
    try{await run();}catch{/* The caller owns error presentation. */}
    finally{running=false;if(!stopped){const immediate=again;again=false;plan(immediate?0:delay());}}
  }
  plan();
  return {wake(){cancel(timer);void tick();}, reschedule(){if(!running)plan();}, stop(){stopped=true;cancel(timer);}};
}
