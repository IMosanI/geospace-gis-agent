import {QgisEnvironment} from './QgisEnvironment';
import { useFloatingWindow } from "./useFloatingWindow";
import React, { useEffect, useRef, useState } from 'react';
import { api } from './api';
export const algorithmNames:Record<string,string>={'native:zonalstatisticsfb':'分区统计','native:buffer':'缓冲区','native:centroids':'要素质心','native:pointonsurface':'面内代表点','native:dissolve':'溶解融合','native:clip':'区域裁剪','native:intersection':'相交分析','native:difference':'擦除分析','native:union':'联合分析','native:mergevectorlayers':'合并图层','native:multiparttosingleparts':'多部件拆分','native:convexhull':'凸包','native:boundingboxes':'外包矩形','native:voronoipolygons':'泰森多边形','native:reprojectlayer':'矢量重投影','native:extractbyattribute':'按属性筛选','native:fixgeometries':'几何修复','native:slope':'DEM坡度','native:aspect':'DEM坡向','native:hillshade':'山体阴影'};
export function QgisCatalog({ onClose, onBuffer, onRun }: { onClose: () => void; onBuffer: () => void; onRun: (id:string) => void }) {
  const floatingRef=useRef<HTMLElement>(null), headerProps=useFloatingWindow(floatingRef);
  const [revision,setRevision]=useState(0);
  const [catalog, setCatalog] = useState<any>(null), [search, setSearch] = useState(''), [selected, setSelected] = useState(''), [help, setHelp] = useState<any>(null), [error, setError] = useState('');
  useEffect(() => {
    const abort = new AbortController(); api('GET', '/v1/providers/qgis/algorithms', undefined, abort.signal).then(setCatalog).catch(e => { if (!abort.signal.aborted) setError(e.message); });
    return () => abort.abort();
  }, [revision]);
  useEffect(() => {
    setHelp(null); setError(''); if (!selected) return;
    const abort = new AbortController(); api('GET', '/v1/providers/qgis/algorithms/' + selected, undefined, abort.signal).then(value=>{if(!abort.signal.aborted)setHelp(value);}).catch(e => { if (!abort.signal.aborted) setError(e.message); });
    return () => abort.abort();
  }, [selected]);
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  const items = (catalog?.algorithms || []).filter((a: any) => words.every(w => (a.id + ' ' + (algorithmNames[a.id]||'') + ' ' + a.name + ' ' + a.group).toLowerCase().includes(w)));
  return <section ref={floatingRef} className="gs-qgis" role="dialog" aria-label="QGIS工具库">
    <header {...headerProps}><span>QGIS 工具库</span><button onClick={onClose} aria-label="关闭QGIS工具库">×</button></header>
    <QgisEnvironment onChanged={()=>setRevision(value=>value+1)}/>
    <p>{catalog ? 'QGIS ' + catalog.version + ' · ' + catalog.count + ' 项本机算法' : '正在读取本机工具环境…'}</p>
    {error && <p className="gs-error" role="alert">{error}</p>}
    <div className="gs-qgis-body"><aside><input value={search} onChange={e => setSearch(e.target.value)} aria-label="搜索QGIS算法" placeholder="搜索名称、分类或算法编号" /><div>{items.map((a: any) => <button className={selected === a.id ? 'active' : ''} key={a.id} onClick={() => setSelected(a.id)}><strong>{algorithmNames[a.id] || a.name}</strong><small>{a.group}</small></button>)}</div></aside><article>
      {help ? <><h2>{algorithmNames[selected] || help.algorithm_details.name}</h2><p>{help.algorithm_details.short_description}</p><small>{selected}</small><h3>算法参数</h3>{Object.entries(help.parameters || {}).map(([key, value]: any) => <div className="gs-qgis-param" key={key}><strong>{value.description}</strong><span>{key} · {value.type?.name}{value.is_destination ? ' · 输出' : ''}</span></div>)}{selected === 'native:buffer' ? <button className="gs-primary" onClick={onBuffer}>打开米制缓冲区工具</button> : help.geospace_execution?.supported ? <><button className="gs-primary" onClick={()=>onRun(selected)}>打开参数窗口</button><p className="gs-muted">参数契约已接入，实际适用性仍取决于输入数据。</p></> : <p className="gs-muted">当前展示已安装算法的真实参数。参数类型或输出暂未接入：{help.geospace_execution?.reasons?.join('；')}</p>}</> : <p className="gs-muted">选择算法查看参数与执行支持情况。</p>}
    </article></div>
  </section>;
}
