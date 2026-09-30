import type * as GeoJSON from "geojson";
export type Position = [number, number];
export type BufferFeature = GeoJSON.Feature<GeoJSON.Polygon>;
export type Tool = { id: string; name: string; description?: string };
export type Run = {
  id: string;
  status: string;
  tool_id: string;
  artifact_id: string | null;
  error: string | null;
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
