import { useId } from "react";
import { MousePointer2 } from "lucide-react";
import { DataSourceField } from "../../components/DataSourceField";
import { coordinateText } from "../../types";
import type { ParameterProps } from "../parameterTypes";

export function BufferParameters({draft, datasets, onPatch, onPick}: ParameterProps) {
  const id = useId();
  return <>
    <label className="field-label" htmlFor={id + "-mode"}>缓冲来源</label>
    <select id={id + "-mode"} className="form-control" value={draft.bufferMode} onChange={event => onPatch({bufferMode: event.target.value as "point" | "dataset"})}>
      <option value="point">地图点</option><option value="dataset">目录数据 / DataRef</option>
    </select>
    {draft.bufferMode === "dataset" && <DataSourceField label="来源数据（必填）" value={draft.sourceId} datasets={datasets} onChange={sourceId => onPatch({sourceId})} />}
    {draft.bufferMode === "point" ? <>
      <div className="context-line"><span>中心点（必填）</span><strong>{coordinateText(draft.point)}</strong></div>
      <div className="panel-actions"><button onClick={onPick}><MousePointer2 size={14} />在地图上选点</button><button disabled={!draft.point} onClick={() => onPatch({point: null})}>清除点</button></div>
    </> : <label className="layer-line"><input type="checkbox" checked={draft.dissolve} onChange={event => onPatch({dissolve: event.target.checked})} /><span>融合缓冲面 / dissolve</span></label>}
    <div className="section-label spaced">02 / 缓冲参数</div>
    <label className="field-label" htmlFor={id + "-distance"}>距离（必填）</label>
    <div className="distance-control"><input id={id + "-distance"} type="number" step="any" min="0.001" value={draft.distance} onChange={event => onPatch({distance: event.target.value})} /><select aria-label="距离单位" value={draft.unit} onChange={event => onPatch({unit: event.target.value as "km" | "m"})}><option value="km">千米</option><option value="m">米</option></select></div>
    <p className="muted">最大 100 km；数据模式最多 1000 条来源。计算使用米制投影；来源须位于同一 UTM 分带与半球，纬度 -80—84°、跨度 ≤ 5°。实际 CRS 与来源保存在成果元信息中。</p>
  </>;
}
