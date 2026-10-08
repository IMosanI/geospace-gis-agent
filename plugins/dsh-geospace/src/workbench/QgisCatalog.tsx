import React, { useEffect, useState } from 'react';
import { api } from './api';
export function QgisCatalog({ onClose, onBuffer }: { onClose: () => void; onBuffer: () => void }) {
  const [catalog, setCatalog] = useState<any>(null), [search, setSearch] = useState(''), [selected, setSelected] = useState(''), [help, setHelp] = useState<any>(null), [error, setError] = useState('');
  useEffect(() => {
    const abort = new AbortController(); api('GET', '/v1/providers/qgis/algorithms', undefined, abort.signal).then(setCatalog).catch(e => { if (!abort.signal.aborted) setError(e.message); });
    return () => abort.abort();
  }, []);
  useEffect(() => {
    setHelp(null); if (!selected) return;
    const abort = new AbortController(); api('GET', '/v1/providers/qgis/algorithms/' + selected, undefined, abort.signal).then(setHelp).catch(e => { if (!abort.signal.aborted) setError(e.message); });
    return () => abort.abort();
  }, [selected]);
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  const items = (catalog?.algorithms || []).filter((a: any) => words.every(w => (a.id + ' ' + a.name + ' ' + a.group).toLowerCase().includes(w)));
  return <section className="gs-qgis" role="dialog" aria-label="QGIS工具库">
    <header><span>QGIS 工具库</span><button onClick={onClose} aria-label="关闭QGIS工具库">×</button></header>
    <p>{catalog ? 'QGIS ' + catalog.version + ' · ' + catalog.count + ' 项本机算法' : '正在读取本机工具环境…'}</p>
    {error && <p className="gs-error" role="alert">{error}</p>}
    <div className="gs-qgis-body"><aside><input value={search} onChange={e => setSearch(e.target.value)} aria-label="搜索QGIS算法" placeholder="搜索名称、分类或算法编号" /><div>{items.map((a: any) => <button className={selected === a.id ? 'active' : ''} key={a.id} onClick={() => setSelected(a.id)}><strong>{a.id === 'native:buffer' ? '缓冲区' : a.name}</strong><small>{a.group}</small></button>)}</div></aside><article>
      {help ? <><h2>{selected === 'native:buffer' ? '缓冲区' : help.algorithm_details.name}</h2><p>{help.algorithm_details.short_description}</p><small>{selected}</small><h3>算法参数</h3>{Object.entries(help.parameters || {}).map(([key, value]: any) => <div className="gs-qgis-param" key={key}><strong>{value.description}</strong><span>{key} · {value.type?.name}{value.is_destination ? ' · 输出' : ''}</span></div>)}{selected === 'native:buffer' ? <button className="gs-primary" onClick={onBuffer}>打开米制缓冲区工具</button> : <p className="gs-muted">当前展示已安装算法的真实参数。此算法尚未接入统一执行与成果校验。</p>}</> : <p className="gs-muted">选择算法查看参数与执行支持情况。</p>}
    </article></div>
  </section>;
}
