import { DataSourceField } from "../../components/DataSourceField";
import type { ParameterProps } from "../parameterTypes";

export function IntersectionParameters({draft, datasets, onPatch}: ParameterProps) {
  return <>
    <DataSourceField label="左侧 / 来源矢量（必填）" value={draft.sourceId} datasets={datasets} onChange={sourceId => onPatch({sourceId})} />
    <DataSourceField label="右侧 / 面掩膜（必填）" value={draft.maskId} datasets={datasets} onChange={maskId => onPatch({maskId})} mask />
    <p className="muted">以合并的 Polygon / MultiPolygon 面掩膜裁剪来源；空掩膜合法。保留源属性、实际点线面与混合维结果，边界接触计入。</p>
  </>;
}
