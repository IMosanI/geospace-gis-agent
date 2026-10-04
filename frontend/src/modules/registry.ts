import { rasterDefinitions,mapDefinition } from "./rasterDefinitions.ts";
import { bufferTool, queryTool, intersectionTool, describeTool } from "./toolDefinitions.ts";
import type { ToolDefinition } from "./types.ts";

export const UTILITY_WINDOW_IDS = ["sources", "workflow", "toolbox", "resources", "planner"] as const;
const reserved = new Set<string>([...UTILITY_WINDOW_IDS, "unsupported", "__proto__", "constructor", "prototype"]);
export function createToolRegistry(definitions: readonly ToolDefinition[]) {
  const entries = new Map<string, Readonly<ToolDefinition>>();
  for (const definition of definitions) {
    if (!/^[a-zA-Z][a-zA-Z0-9_.-]{0,127}$/.test(definition.id) || entries.has(definition.id) || reserved.has(definition.id))
      throw new Error("Duplicate, invalid or reserved tool id: " + definition.id);
    if (!definition.title.trim() || !definition.category.trim() ||
        [definition.defaultDraft, definition.buildInput, definition.acceptArtifact].some(value => typeof value !== "function"))
      throw new Error("Invalid Web tool contract: " + definition.id);
    const draft = structuredClone(definition.defaultDraft());
    if (!draft || typeof draft !== "object" || typeof draft.sourceId !== "string" || typeof draft.prompt !== "string")
      throw new Error("Invalid initial draft: " + definition.id);
    entries.set(definition.id, Object.freeze({...definition}));
  }
  return Object.freeze({
    definitions: Object.freeze([...entries.values()]),
    get: (id: string) => entries.get(id),
    require: (id: string) => {
      const definition = entries.get(id);
      if (!definition) throw new Error("Unknown Web tool: " + id);
      return definition;
    },
  });
}
export type ToolRegistry = ReturnType<typeof createToolRegistry>;

// Enforce one form per tool at the developer composition boundary.
export function bindToolForms<T>(registry: ToolRegistry, contributions: readonly {id: string; Parameters: T}[]) {
  const forms = new Map<string, T>();
  for (const contribution of contributions) {
    registry.require(contribution.id);
    if (forms.has(contribution.id) || typeof contribution.Parameters !== "function")
      throw new Error("Duplicate or invalid Web form: " + contribution.id);
    forms.set(contribution.id, contribution.Parameters);
  }
  return registry.definitions.map(definition => {
    const Parameters = forms.get(definition.id);
    if (!Parameters) throw new Error("Missing Web form: " + definition.id);
    return {...definition, Parameters};
  });
}
export const toolRegistry = createToolRegistry([bufferTool, queryTool, intersectionTool, describeTool,...rasterDefinitions,mapDefinition]);
export const TOOL_IDS = toolRegistry.definitions.map(tool => tool.id);
export const TOOL_TITLES = Object.fromEntries(toolRegistry.definitions.map(tool => [tool.id, tool.title]));
