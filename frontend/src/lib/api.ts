import type {
  Artifact,
  RasterDescriptor,
  DatasetDescriptor,
  FeatureCollection,
  Run,
  SourceCreate,
  SourceImport,
  SourceRecord,
  Tool,
  ToolDecision,
  WorkflowRecord,
  WorkflowRequest,
} from "../types";
const baseUrl = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");
export const assetUrl=(path:string)=>baseUrl+path;
export async function getJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(baseUrl + path, init);
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail =
        typeof body.detail === "string"
          ? body.detail
          : JSON.stringify(body.detail || body);
    } catch {
      /* HTTP fallback */
    }
    throw new Error(response.status + " " + detail);
  }
  return response.json() as Promise<T>;
}
const post = <T>(path: string, body: unknown) =>
  getJson<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
export type ModuleStatus = {id: string; name: string; version: string; description?: string; dependencies: string[]; enabled: boolean; tool_ids: string[]};
export const api = {
  plans:()=>getJson<{plans:any[]}>("/v1/plans"),
  createPlan:(request:unknown)=>post<any>("/v1/plans",request),
  rasters:()=>getJson<{rasters:RasterDescriptor[]}>('/v1/rasters'),
  raster:(id:string)=>getJson<RasterDescriptor>('/v1/rasters/'+encodeURIComponent(id)),
  demoRasters:()=>post<{rasters:RasterDescriptor[]}>('/v1/rasters/demo',{}),
  uploadRaster:(name:string,blob:Blob)=>getJson<RasterDescriptor>('/v1/rasters?name='+encodeURIComponent(name),{method:'POST',headers:{'Content-Type':'image/tiff'},body:blob}),
  resources:()=>getJson<{resources:any[]}>('/v1/resources'),
  searchStac:(request:unknown)=>post<{items:any[];truncated:boolean}>('/v1/resources/stac/search',request),
  modules: () => getJson<{modules: ModuleStatus[]}>("/v1/modules"),
  sources: () => getJson<{ sources: SourceRecord[] }>("/v1/sources"),
  createSource: (source: SourceCreate) => post<SourceRecord>("/v1/sources", source),
  importSource: (id: string, request: SourceImport) =>
    post<DatasetDescriptor>("/v1/sources/" + encodeURIComponent(id) + "/import", request),
  workflows: () => getJson<{ workflows: WorkflowRecord[] }>("/v1/workflows"),
  workflow: (id: string) => getJson<WorkflowRecord>("/v1/workflows/" + encodeURIComponent(id)),
  createWorkflow: (graph: WorkflowRequest) => post<WorkflowRecord>("/v1/workflows", graph),
  health: () => getJson<unknown>("/health"),
  tools: () => getJson<{ tools: Tool[] }>("/v1/tools"),
  decisionStatus: () =>
    getJson<{ configured: boolean }>("/v1/decisions/status"),
  decide: (goal: string, dataset_id?: string, secondary_dataset_id?: string,raster_id?:string) =>
    post<ToolDecision>("/v1/decisions/tool", { goal, dataset_id, secondary_dataset_id,raster_id }),
  datasets: () => getJson<{ datasets: DatasetDescriptor[] }>("/v1/datasets"),
  dataset: (id: string) =>
    getJson<DatasetDescriptor>("/v1/datasets/" + encodeURIComponent(id)),
  features: (id: string) =>
    getJson<FeatureCollection>(
      "/v1/datasets/" + encodeURIComponent(id) + "/features",
    ),
  upload: (name: string, geojson: FeatureCollection) =>
    post<DatasetDescriptor>("/v1/datasets", { name, geojson }),
  createRun: (
    tool_id: string,
    input: Record<string, unknown>,
    prompt: string,
  ) =>
    post<Run>("/v1/runs", {
      tool_id,
      input,
      prompt: prompt.trim() || undefined,
      context: { client: "web", crs: "EPSG:4326" },
    }),
  run: (id: string) => getJson<Run>("/v1/runs/" + encodeURIComponent(id)),
  artifact: (id: string) =>
    getJson<Artifact>("/v1/artifacts/" + encodeURIComponent(id)),
};
