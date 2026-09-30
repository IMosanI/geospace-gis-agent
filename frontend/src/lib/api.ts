import type { BufferFeature, Run, Tool, ToolDecision } from "../types";
const baseUrl = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");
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
      /* Use HTTP status text. */
    }
    throw new Error(response.status + " " + detail);
  }
  return response.json() as Promise<T>;
}
export const api = {
  health: () => getJson<unknown>("/health"),
  tools: () => getJson<{ tools: Tool[] }>("/v1/tools"),
  decisionStatus: () =>
    getJson<{ configured: boolean }>("/v1/decisions/status"),
  decide: (goal: string) =>
    getJson<ToolDecision>("/v1/decisions/tool", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ goal }),
    }),
  createRun: (
    point: [number, number],
    distance: number,
    unit: "km" | "m",
    prompt: string,
  ) =>
    getJson<Run>("/v1/runs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        tool_id: "vector.buffer",
        input: {
          geometry: { type: "Point", coordinates: point },
          distance,
          unit,
        },
        prompt: prompt.trim() || undefined,
        context: { client: "web", crs: "EPSG:4326" },
      }),
    }),
  run: (id: string) => getJson<Run>("/v1/runs/" + id),
  artifact: (id: string) => getJson<BufferFeature>("/v1/artifacts/" + id),
};
