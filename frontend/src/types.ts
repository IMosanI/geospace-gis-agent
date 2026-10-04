import type * as GeoJSON from "geojson";
export type Position = [number, number];
export type BufferFeature = GeoJSON.Feature;
export type SourceKind = "ogc_features" | "arcgis_features" | "geojson";
export type SourceCollection = {
  id: string;
  title: string;
  description?: string;
  bbox?: [number, number, number, number];
  geometry_type?: string;
};
export type SourceCreate = { name: string; kind: SourceKind; endpoint: string };
export type SourceRecord = Omit<SourceCreate, "kind"> & {
  kind: string;
  id: string;
  created_at: string;
  collections: SourceCollection[];
  collections_truncated: boolean;
  adapter_version?: string | null;
};
export type SourceImport = {
  collection_id: string;
  name: string;
  bbox?: [number, number, number, number];
  max_features: number;
};
export type SourceProvenance = {
  source_id: string;
  kind: string;
  endpoint: string;
  collection_id: string;
  query_bbox?: [number, number, number, number] | null;
  fetched_at: string;
  feature_count: number;
  page_count: number;
  complete: true;
  adapter_version?: string | null;
};
export type DatasetDescriptor = {
  id: string;
  name: string;
  version: number | string;
  feature_count: number;
  geometry_types: string[];
  fields: {
    name: string;
    type: "string" | "number" | "boolean" | "null" | "mixed";
  }[];
  bbox: [number, number, number, number] | null;
  byte_size: number;
  created_at: string;
  source?: SourceProvenance | null;
};
export type FeatureCollection = GeoJSON.FeatureCollection & {
  metadata?: Record<string, unknown> & {
    dataset_id?: string;
    total_count?: number;
    matched_count?: number;
    filters?: Record<string, unknown>;
  };
};
export type DatasetSummary = {
  type: "DatasetSummary";
  dataset?: DatasetDescriptor;
  source?: DataRef;
  summary?: Omit<DatasetDescriptor, "id" | "created_at">;
};
export type DataRef = { kind: "dataset" | "artifact"; id: string };
export type NodeRef = { node_id: string };
export type WorkflowNode = {
  id: string;
  tool_id: string;
  input: Record<string, unknown>;
  depends_on?: string[];
};
export type WorkflowRequest = {
  schema_version: "1.0.0";
  name: string;
  nodes: WorkflowNode[];
  context?: Record<string, unknown>;
  output_node_id?: string;
};
export type WorkflowStep = {
  id: string;
  tool_id: string;
  status: "pending" | "running" | "succeeded" | "failed" | "skipped";
  run_id?: string | null;
  artifact_id?: string | null;
  error?: string | null;
};
export type WorkflowRecord = {
  id: string;
  name: string;
  status: "running" | "succeeded" | "failed";
  created_at: string;
  context: Record<string, unknown>;
  graph: WorkflowRequest;
  nodes: WorkflowStep[];
  execution_order: string[];
  final_artifact_id: string | null;
  error?: string | null;
};
export type RasterDescriptor = {id:string;name:string;version:string;created_at:string;width:number;height:number;count:number;crs:string;transform:number[];bounds:[number,number,number,number];byte_size:number;role:string;provenance:Record<string,any>;bands:{index:number;name:string;dtype:string;nodata:number|null;nodata_is_nan:boolean;scale:number;offset:number;unit:string|null;valid_count:number;minimum:number|null;maximum:number|null;mean:number|null}[]};
export type RasterResult = {type:'RasterResult';raster:RasterDescriptor;preview:{url:string;bounds:[number,number,number,number]};download_url:string;metadata:Record<string,unknown>};
export type MapLayout = {type:'MapLayout';title:string;legend:string;bbox:number[];feature_count:number;projection:string;download_url:string;metadata:Record<string,unknown>};
export type Artifact = BufferFeature | FeatureCollection | DatasetSummary | RasterResult | MapLayout;
export type MapData = BufferFeature | FeatureCollection;
export function mapArtifact(artifact: Artifact | null): MapData | null {
  return artifact && (artifact.type === "Feature" || artifact.type === "FeatureCollection") ? artifact : null;
}
export type Tool = { id: string; name: string; description?: string };
export type Run = {
  id: string;
  status: string;
  tool_id: string;
  artifact_id: string | null;
  error: string | null;
  input?: Record<string, unknown>;
};
export type ToolDecision = {
  choice: string;
  confidence: number;
  probabilities: Record<string, number>;
  model: string;
  decision_scope: string;
};
export type LogEntry = {
  id: number;
  time: string;
  message: string;
  tone?: "success" | "error";
};
export const INITIAL_CENTER: Position = [114.1694, 22.3193];
export function coordinateText(point: Position | null): string {
  return point
    ? Math.abs(point[1]).toFixed(5) +
        "° " +
        (point[1] >= 0 ? "N" : "S") +
        "  /  " +
        Math.abs(point[0]).toFixed(5) +
        "° " +
        (point[0] >= 0 ? "E" : "W")
    : "—";
}
