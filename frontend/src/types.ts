import type * as GeoJSON from "geojson";
export type Position = [number, number];
export type BufferFeature = GeoJSON.Feature<GeoJSON.Polygon>;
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
};
export type FeatureCollection = GeoJSON.FeatureCollection & {
  metadata?: {
    dataset_id: string;
    total_count: number;
    matched_count: number;
    filters: Record<string, unknown>;
  };
};
export type DatasetSummary = {
  type: "DatasetSummary";
  dataset: DatasetDescriptor;
};
export type Artifact = BufferFeature | FeatureCollection | DatasetSummary;
export type MapData = BufferFeature | FeatureCollection;
export function mapArtifact(artifact: Artifact | null): MapData | null {
  return artifact && artifact.type !== "DatasetSummary" ? artifact : null;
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
