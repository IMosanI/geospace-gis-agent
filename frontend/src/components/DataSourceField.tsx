import { useId } from "react";
import { SourceMetadata } from "./SourceMetadata";
import type { DatasetDescriptor } from "../types";
import { polygonMask } from "../lib/workflow";
export function DataSourceField({ label, value, datasets, onChange, mask = false }: {
  label: string; value: string; datasets: DatasetDescriptor[]; onChange: (id: string) => void; mask?: boolean;
}) {
  const id = useId();
  const selected = datasets.find(item => item.id === value);
  return <div className="tool-source">
    <label className="field-label" htmlFor={id}>{label}</label>
    <select id={id} className="form-control" value={value} onChange={event => onChange(event.target.value)}>
      <option value="">选择目录数据</option>
      {value && !selected && <option value={value}>已不在目录中 / {value}</option>}
      {datasets.map(item => <option key={item.id} value={item.id} disabled={mask && !polygonMask(item)}>{item.name} · {item.feature_count} 条{mask && !polygonMask(item) ? "（须为面）" : ""}</option>)}
    </select>
    <SourceMetadata source={selected?.source} />
    {selected && <p className="source-metadata">{selected.geometry_types.join(" / ") || "空集"} · {selected.feature_count} 条 · 内容版本 {selected.version}<br /><code>{selected.id}</code> · WGS84</p>}
  </div>;
}
