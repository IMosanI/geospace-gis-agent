import type { SourceKind } from "../types.ts";
import type { SourceDraft } from "./sources.ts";

/** Developer controlled form descriptors; backend descriptors never supply executable UI. */
export type SourceAdapterDescriptor = {
  kind: SourceKind; name: string; shortName: string; presetLabel: string;
  endpointPlaceholder: string; discoveryInstructions: string; importInstructions: string;
  exampleInstructions: string; preset: SourceDraft;
};
export function defineSourceAdapters(descriptors: readonly SourceAdapterDescriptor[]) {
  const registry = new Map<string, SourceAdapterDescriptor>();
  for (const descriptor of descriptors) {
    if (registry.has(descriptor.kind)) throw new Error("重复的来源适配器 ID：" + descriptor.kind);
    if (descriptor.preset.kind !== descriptor.kind) throw new Error("来源预设类型与适配器不一致：" + descriptor.kind);
    registry.set(descriptor.kind, descriptor);
  }
  return registry as ReadonlyMap<string, SourceAdapterDescriptor>;
}
const pagedInstructions = "默认 1000，最多 10000 条 / 5 MiB / 10 页。超限时请求失败，不保存部分数据。可缩小 bbox 后重试。仅支持默认 WGS84；本轮不提供 SQL / CQL、认证或实时远程图层。";
export const SOURCE_ADAPTERS = defineSourceAdapters([
  {
    kind: "ogc_features", name: "OGC API Features", shortName: "OGC", presetLabel: "填入 OGC 示例",
    endpointPlaceholder: "https://… / API 根",
    discoveryInstructions: "匿名只读 HTTPS 服务；填写服务根 URL。示例按钮只填入参数，点击发现才访问远端。",
    importInstructions: pagedInstructions,
    exampleInstructions: "公开示例：OGC obs 为 5 个观察点，用于连接器验证，非正式研究数据。",
    preset: { kind: "ogc_features", name: "公开观察点 / pygeoapi", endpoint: "https://demo.pygeoapi.io/stable", collectionId: "obs", snapshotName: "公开观察点快照（示例）", bbox: "", maxFeatures: "1000" },
  },
  {
    kind: "arcgis_features", name: "ArcGIS FeatureServer", shortName: "ArcGIS", presetLabel: "填入 ArcGIS 示例",
    endpointPlaceholder: "https://… / FeatureServer",
    discoveryInstructions: "匿名只读 HTTPS 服务；填写服务根 URL。示例按钮只填入参数，点击发现才访问远端。",
    importInstructions: pagedInstructions,
    exampleInstructions: "公开示例：ArcGIS layer 0 预填加州 bbox，用于连接器验证，非正式研究数据。",
    preset: { kind: "arcgis_features", name: "公开地震 / ArcGIS", endpoint: "https://sampleserver6.arcgisonline.com/arcgis/rest/services/Earthquakes_Since1970/FeatureServer", collectionId: "0", snapshotName: "加州地震快照（示例）", bbox: "-125,32,-114,42", maxFeatures: "1000" },
  },
  {
    kind: "geojson", name: "GeoJSON FeatureCollection", shortName: "GeoJSON", presetLabel: "填入 GeoJSON 示例",
    endpointPlaceholder: "https://… / data.geojson",
    discoveryInstructions: "填写匿名 HTTPS 静态 GeoJSON 文档 URL（FeatureCollection）；发现最多读取 1 MiB，集合固定为 data。示例按钮只填入参数，点击发现才访问远端。",
    importInstructions: "先完整下载静态文档（最多 5 MiB / 全源 10000 个要素），再在本地按 WGS84 bbox 精确相交筛选。默认最多 1000 个匹配要素，上限 10000；超限失败，不保存部分数据。静态文档不接受分页。",
    exampleInstructions: "公开美国城市示例来自 leafmap 的历史示例文件，用于连接器验证，非正式研究数据或当前人口普查资料。",
    preset: { kind: "geojson", name: "公开美国城市 / GeoJSON 示例", endpoint: "https://raw.githubusercontent.com/opengeos/leafmap/8629c620422fb0159285872f0c9437002a4de689/examples/data/us_cities.geojson", collectionId: "data", snapshotName: "公开美国城市快照（示例）", bbox: "", maxFeatures: "1000" },
  },
]);
export const getSourceAdapter = (kind: string) => SOURCE_ADAPTERS.get(kind);
export const unsupportedSourceKind = (kind: string) => "当前 Web 编辑器不支持来源类型：" + kind + "。请选择受支持的连接。";
export const sourceKindName = (kind: string, short = false) => {
  const adapter = getSourceAdapter(kind);
  return adapter ? (short ? adapter.shortName : adapter.name) : "未知来源类型（" + kind + "）";
};
export const SOURCE_PRESETS = Object.fromEntries([...SOURCE_ADAPTERS].map(([kind, adapter]) => [kind, adapter.preset])) as Record<SourceKind, SourceDraft>;
