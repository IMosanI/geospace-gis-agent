import { useEffect, useRef, useSyncExternalStore } from "react";
import { api } from "../lib/api";
import { createSourcesController, type SourcesOptions } from "../lib/sources.ts";

export function useSources(options: SourcesOptions) {
  const ref = useRef<ReturnType<typeof createSourcesController> | null>(null);
  if (!ref.current) ref.current = createSourcesController(options, api);
  const store = ref.current;
  store.updateOptions(options);
  const state = useSyncExternalStore(store.subscribe, store.getSnapshot, store.getSnapshot);
  useEffect(() => { store.activate(); void store.refresh(); return () => store.dispose(); }, [store]);
  return { state, patch: store.patch, select: store.select, preset: store.preset,
    refresh: store.refresh, discover: store.discover, importSnapshot: store.importSnapshot,
    invalidate: store.invalidate, reset: store.reset };
}
