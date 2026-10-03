import type { SourceProvenance } from "../types";

export const sourceKindLabel = (source: SourceProvenance) => source.kind === "ogc_features" ? "OGC API Features" : "ArcGIS FeatureServer";
export function SourceMetadata({ source }: { source: SourceProvenance | null | undefined }) {
  if (!source) return null;
  return <p className="source-metadata source-origin">
    在线快照 · {sourceKindLabel(source)}<br />
    <code>{source.endpoint}</code><br />
    集合 / 图层 {source.collection_id} · bbox {source.query_bbox?.join(", ") || "未指定"}<br />
    获取于 {source.fetched_at}<br />
    完整查询（服务声明范围） · {source.feature_count} 条 / {source.page_count} 页
  </p>;
}
