import { toolRegistry, bindToolForms } from "./registry";
import { parameterContributions } from "./parameters";

export const webTools = bindToolForms(toolRegistry, parameterContributions);
export const webTool = (id: string) => webTools.find(tool => tool.id === id);
