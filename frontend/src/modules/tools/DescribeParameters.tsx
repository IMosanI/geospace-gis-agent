import { DataSourceField } from "../../components/DataSourceField";
import type { ParameterProps } from "../parameterTypes";

export function DescribeParameters({draft, datasets, onPatch}: ParameterProps) {
  return <>
    <DataSourceField label="来源数据（必填）" value={draft.sourceId} datasets={datasets} onChange={sourceId => onPatch({sourceId})} />
    <p className="muted">读取目录数据的要素数、几何、字段类型、范围与内容版本。成果是 JSON 摘要，可查看或导出。</p>
  </>;
}
