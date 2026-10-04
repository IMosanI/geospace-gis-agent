import { rasterDefinitions,mapDefinition } from "./rasterDefinitions";
import { rasterParameters,MapParameters } from "./RasterParameters";
import { bufferTool, queryTool, intersectionTool, describeTool } from "./toolDefinitions";
import { BufferParameters } from "./tools/BufferParameters";
import { QueryParameters } from "./tools/QueryParameters";
import { IntersectionParameters } from "./tools/IntersectionParameters";
import { DescribeParameters } from "./tools/DescribeParameters";

export const parameterContributions = [
  {id: bufferTool.id, Parameters: BufferParameters},
  {id: queryTool.id, Parameters: QueryParameters},
  {id: intersectionTool.id, Parameters: IntersectionParameters},
  {id: describeTool.id, Parameters: DescribeParameters},
  ...rasterDefinitions.map(definition=>({id:definition.id,Parameters:rasterParameters(definition)})),
  {id:mapDefinition.id,Parameters:MapParameters},
];
