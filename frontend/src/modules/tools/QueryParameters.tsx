import { DataSourceField } from "../../components/DataSourceField";
import { QueryFields } from "../../components/Panels";
import type { ParameterProps } from "../parameterTypes";

export function QueryParameters({draft, datasets, onPatch}: ParameterProps) {
  const source = datasets.find(item => item.id === draft.sourceId);
  return <>
    <DataSourceField label="来源数据（必填）" value={draft.sourceId} datasets={datasets} onChange={sourceId => onPatch({sourceId})} />
    <div className="section-label spaced">02 / 查询条件</div>
    <QueryFields form={draft.query} dataset={source} onChange={patch => onPatch({query: {...draft.query, ...patch}})} />
    <p className="muted">条件可留空；bbox 须满足西小于东、南小于北。几何边界接触计入；0 条命中为成功成果。属性值按显式类型比较。</p>
  </>;
}
