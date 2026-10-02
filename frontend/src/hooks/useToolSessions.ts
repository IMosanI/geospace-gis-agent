import { useEffect, useRef, useSyncExternalStore } from "react";
import { api } from "../lib/api";
import { createToolSessionsController, type ToolSessionsOptions } from "../lib/toolSessions.ts";

export function useToolSessions(options: ToolSessionsOptions) {
  const storeRef = useRef<ReturnType<typeof createToolSessionsController> | null>(null);
  if (!storeRef.current) storeRef.current = createToolSessionsController(options, api);
  const store = storeRef.current;
  store.updateOptions(options);
  const sessions = useSyncExternalStore(store.subscribe, store.getSnapshot, store.getSnapshot);
  useEffect(() => {
    store.activate();
    return () => store.dispose();
  }, [store]);
  return {
    sessions,
    ensure: store.ensure,
    patch: store.patch,
    pickPoint: store.pickPoint,
    execute: store.execute,
    isCurrent: store.isCurrent,
    reset: store.reset,
  };
}
