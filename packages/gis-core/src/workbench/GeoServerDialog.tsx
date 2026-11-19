import {useDockedPanel} from './WorkspaceViews';
import React, { useEffect, useRef, useState } from 'react';
import { api } from './api';
import { useFloatingWindow } from './useFloatingWindow';
import { geoserverComplete, geoserverRetry, geoserverZip } from './geoserverForm.mjs';

const emptyConnection = { name: '', endpoint: '', user: '', password: '' };
export function GeoServerDialog({ projectId, onClose, onImported, onConnectionChanged }: {
  projectId: string; onClose: () => void; onImported: (receipt: any) => Promise<void>; onConnectionChanged: () => Promise<void>;
}) {
 const docked=useDockedPanel();
  const floating = useRef<HTMLElement>(null), header = useFloatingWindow(floating);
  const lifetime = useRef<AbortController | null>(null), attempts = useRef<Record<string, any>>({});
  const [connections, setConnections] = useState<any[]>([]), [connectionId, setConnectionId] = useState('');
  const [form, setForm] = useState(emptyConnection), [editing, setEditing] = useState(true), [reconnecting, setReconnecting] = useState(false);
  const [workspaces, setWorkspaces] = useState<any[]>([]), [workspace, setWorkspace] = useState(''), [newWorkspace, setNewWorkspace] = useState('');
  const [layers, setLayers] = useState<any[]>([]), [selected, setSelected] = useState(''), [search, setSearch] = useState(''), [confirmName, setConfirmName] = useState('');
  const [mode, setMode] = useState('shapefile'), [file, setFile] = useState<File | null>(null), [storeName, setStoreName] = useState('');
  const [databases, setDatabases] = useState<any[]>([]), [databaseId, setDatabaseId] = useState(''), [tables, setTables] = useState<any[]>([]), [tableKey, setTableKey] = useState(''), [shareCredentials, setShareCredentials] = useState(false);
  const [busy, setBusy] = useState('loading'), [error, setError] = useState(''), [notice, setNotice] = useState('');
  const base = '/v1/projects/' + projectId + '/geoserver/connections', dbBase = '/v1/projects/' + projectId + '/connections';
  const connection = connections.find(value => value.id === connectionId), layer = layers.find(value => value.name === selected);
  const table = tables.find(value => JSON.stringify([value.schema_name, value.table_name]) === tableKey);
  const qualifiedName = layer ? workspace + ':' + layer.name : '';
  const current = (controller: AbortController) => lifetime.current === controller && !controller.signal.aborted;
  async function reload(controller: AbortController, preferred?: string) {
    const result = await api('GET', base, undefined, controller.signal);
    if (!current(controller)) return;
    setConnections(result.connections);
    setConnectionId(old => preferred || (result.connections.some((value: any) => value.id === old) ? old : result.connections[0]?.id || ''));
    if (result.connections.length) setEditing(false);
  }
  useEffect(() => {
    const controller = new AbortController(); lifetime.current = controller; attempts.current = {};
    setConnections([]); setConnectionId(''); setDatabases([]); setDatabaseId(''); setForm(emptyConnection); setEditing(true); setReconnecting(false);
    setBusy('loading'); setError(''); setNotice(''); setFile(null); setShareCredentials(false);
    void Promise.allSettled([
      reload(controller),
      api('GET', dbBase, undefined, controller.signal).then(reply => { if (current(controller)) setDatabases(reply.connections.filter((value: any) => value.connected)); }),
    ]).then(results => {
      if (!current(controller)) return;
      const failed = results.find(result => result.status === 'rejected');
      if (failed?.status === 'rejected') setError(failed.reason.message);
      setBusy('');
    });
    return () => { controller.abort(); };
  }, [projectId]);
  useEffect(() => {
    let active = true; const controller = lifetime.current!;
    setWorkspaces([]); setWorkspace(''); setLayers([]); setSelected(''); setConfirmName('');
    if (connection?.connected) void api('GET', base + '/' + connectionId + '/workspaces', undefined, controller.signal)
      .then(reply => { if (active && current(controller)) { setWorkspaces(reply.workspaces); setWorkspace(reply.workspaces.length === 1 ? reply.workspaces[0].name : ''); } })
      .catch(e => { if (active && current(controller)) setError(e.message); });
    return () => { active = false; };
  }, [projectId, connectionId, connection?.connected]);
  useEffect(() => {
    let active = true; const controller = lifetime.current!;
    setLayers([]); setSelected(''); setConfirmName('');
    if (connection?.connected && workspace) void api('POST', base + '/' + connectionId + '/catalog', { workspace }, controller.signal)
      .then(reply => { if (active && current(controller)) setLayers(reply.layers); })
      .catch(e => { if (active && current(controller)) setError(e.message); });
    return () => { active = false; };
  }, [projectId, connectionId, connection?.connected, workspace]);
  useEffect(() => {
    let active = true; const controller = lifetime.current!;
    setTables([]); setTableKey(''); setShareCredentials(false);
    if (databaseId) void api('GET', dbBase + '/' + databaseId + '/tables', undefined, controller.signal)
      .then(reply => { if (active && current(controller)) setTables(reply.tables); })
      .catch(e => { if (active && current(controller)) setError(e.message); });
    return () => { active = false; };
  }, [projectId, databaseId, connectionId]);
  async function operate(label: string, action: (controller: AbortController) => Promise<void>) {
    if (busy) return;
    const controller = lifetime.current!; setBusy(label); setError(''); setNotice('');
    try { await action(controller); }
    catch (e: any) { if (current(controller)) setError(e.message); }
    finally { if (current(controller)) setBusy(''); }
  }
  function edit(reconnect = false) {
    setReconnecting(reconnect); setEditing(true); setError('');
    setForm(reconnect && connection ? { name: connection.name, endpoint: connection.endpoint, user: connection.user, password: '' } : emptyConnection);
  }
  async function connect(event: React.FormEvent) {
    event.preventDefault();
    await operate('正在连接…', async controller => {
      try {
        const payload = { name: form.name.trim(), endpoint: form.endpoint.trim(), user: form.user.trim(), password: form.password };
        if (!payload.name || !payload.endpoint || !payload.user || !payload.password) throw new Error('请填写连接名称、服务地址、用户名和密码');
        let result: any;
        try { result = await api('POST', reconnecting ? base + '/' + connectionId + '/reconnect' : base, payload, controller.signal); }
        finally { if (current(controller)) setForm(old => ({ ...old, password: '' })); }
        if (!current(controller)) return;
        await reload(controller, result.id);
        if (current(controller)) await onConnectionChanged();
      } finally { if (current(controller)) setForm(old => ({ ...old, password: '' })); }
    });
  }
  async function catalog(controller: AbortController) {
    const reply = await api('POST', base + '/' + connectionId + '/catalog', { workspace }, controller.signal);
    if (current(controller)) { setLayers(reply.layers); setSelected(''); setConfirmName(''); }
  }
  async function write(controller: AbortController, action: string, body: any) {
    const path = base + '/' + connectionId + '/' + action;
    const reply = await api('POST', path, geoserverRetry(attempts.current, path, body), controller.signal, 90000);
    if (reply?.status === 'complete' || action === 'map-layers' && reply?.layer_id) delete attempts.current[path];
    return reply;
  }
  async function publish(event: React.FormEvent) {
    event.preventDefault();
    await operate('正在发布…', async controller => {
      if (!workspace || !storeName.trim()) throw new Error('请选择工作区并填写存储名称');
      let body: any = { workspace, store_name: storeName.trim() };
      if (mode === 'shapefile') {
        const zip = geoserverZip(file), bytes = new Uint8Array(await zip.arrayBuffer());
        if (!current(controller)) return;
        let binary = ''; for (let offset = 0; offset < bytes.length; offset += 32768) binary += String.fromCharCode(...bytes.subarray(offset, offset + 32768));
        body = { ...body, filename: zip.name, content_base64: btoa(binary) };
      } else {
        if (!databaseId || !table || !shareCredentials) throw new Error('请选择 PostGIS 空间表，并确认向 GeoServer 提供数据库凭据');
        body = { ...body, database_connection_id: databaseId, schema_name: table.schema_name, table: table.table_name, share_database_credentials: true };
      }
      const result = geoserverComplete(await write(controller, 'publish-' + mode, body));
      if (!current(controller)) return;
      setNotice('已发布 ' + result.qualified_name + '。可在目录中选择并添加到地图。');
      await catalog(controller);
      if (current(controller)) setSelected(result.layer_name);
    });
  }
  return <section ref={floating} className="gs-tool gs-stac-dialog" role={docked?'region':'dialog'} data-workspace-panel={docked||undefined} aria-label="GeoServer 发布管理" style={docked?undefined:{ left: 24, top: 42 }}>
    <header {...header}><span>GeoServer 发布管理</span>{!docked&&<button aria-label="关闭 GeoServer 窗口" onClick={onClose}>×</button>}</header>
    <div className="gs-stac-body"><div>
      <h3>服务连接</h3><div className="gs-db-toolbar"><select aria-label="GeoServer 连接" value={connectionId} disabled={!!busy} onChange={e => { setConnectionId(e.target.value); setEditing(false); setForm(emptyConnection); setError(''); }}><option value="">选择已保存连接</option>{connections.map(value => <option key={value.id} value={value.id}>{value.name} · {value.connected ? '已连接' : '未连接'}</option>)}</select><button disabled={!!busy} onClick={() => edit()}>新建连接</button>{connection && <><button disabled={!!busy} onClick={() => edit(true)}>重新连接</button><button disabled={!!busy || !connection.connected} onClick={() => operate('正在断开…', async controller => { await api('POST', base + '/' + connectionId + '/disconnect', undefined, controller.signal); if (!current(controller)) return; await reload(controller, connectionId); if (current(controller)) await onConnectionChanged(); })}>断开连接</button></>}</div>
      {connection && <p className="gs-muted">{connection.endpoint} · {connection.user}</p>}
      {editing && <form onSubmit={connect}><h3>{reconnecting ? '重新连接服务' : '新建服务连接'}</h3>{([['name', '连接名称'], ['endpoint', 'GeoServer 地址'], ['user', '用户名'], ['password', '密码']] as const).map(([key, label]) => <label key={key}>{label}<input aria-label={'GeoServer ' + label} type={key === 'password' ? 'password' : key === 'endpoint' ? 'url' : 'text'} autoComplete={key === 'password' ? 'new-password' : 'off'} value={form[key]} required disabled={!!busy} onChange={e => setForm(old => ({ ...old, [key]: e.target.value }))} placeholder={key === 'endpoint' ? 'https://服务器/geoserver' : undefined}/></label>)}<p className="gs-muted">密码提交后立即从表单清空，仅用于本次服务连接；重新连接时需重新输入。</p><button className="gs-primary" disabled={!!busy}>测试并连接</button></form>}
      {connection && !connection.connected && <p className="gs-muted">请重新连接后管理工作区与图层。</p>}
      {connection?.connected && <><h3>工作区与目录</h3><label>工作区<select aria-label="GeoServer 工作区" value={workspace} disabled={!!busy} onChange={e => { setWorkspace(e.target.value); setNotice(''); }}><option value="">选择工作区</option>{workspaces.map(value => <option key={value.name}>{value.name}</option>)}</select></label>
        <form onSubmit={event => { event.preventDefault(); void operate('正在创建工作区…', async controller => { if (!newWorkspace.trim()) throw new Error('请填写工作区名称'); const result = geoserverComplete(await write(controller, 'workspaces', { name: newWorkspace.trim() })); if (!current(controller)) return; const reply = await api('GET', base + '/' + connectionId + '/workspaces', undefined, controller.signal); if (current(controller)) { setWorkspaces(reply.workspaces); setWorkspace(result.workspace); setNotice(result.created ? '工作区已创建。' : '工作区已存在。'); } }); }}><label>新工作区名称<input aria-label="新工作区名称" value={newWorkspace} onChange={e => setNewWorkspace(e.target.value)} disabled={!!busy} required/></label><button disabled={!!busy}>创建工作区</button></form>
        <label>搜索已发布图层<input aria-label="搜索 GeoServer 图层" value={search} disabled={!!busy} onChange={e => setSearch(e.target.value)}/></label><label>已发布图层<select aria-label="GeoServer 图层" value={selected} disabled={!!busy || !workspace} onChange={e => { setSelected(e.target.value); setConfirmName(''); }}><option value="">选择图层</option>{layers.filter(value => value.name.toLowerCase().includes(search.toLowerCase())).map(value => <option key={value.name} value={value.name}>{value.name}{value.type === 'VECTOR' ? ' · 矢量' : value.type === 'RASTER' ? ' · 栅格' : ''}{value.enabled === false ? ' · 已禁用' : ''}</option>)}</select></label><button disabled={!!busy || !workspace} onClick={() => operate('正在刷新目录…', catalog)}>刷新目录</button>
        {layer && <><p className="gs-muted">{qualifiedName}</p><button className="gs-primary" disabled={!!busy || layer.enabled === false} onClick={() => operate('正在添加 WMS…', async controller => { const receipt = await write(controller, 'map-layers', { workspace, layer_name: layer.name, name: qualifiedName }); if (!current(controller)) return; await onImported(receipt); if (current(controller)) setNotice('已将 ' + qualifiedName + ' 添加到当前地图。'); })}>添加 WMS 到地图</button><label>移除确认：输入 {qualifiedName}<input aria-label="移除图层确认名称" value={confirmName} disabled={!!busy} autoComplete="off" onChange={e => setConfirmName(e.target.value)}/></label><p className="gs-muted">仅移除发布图层；不删除底层数据库表、源文件或存储。图层组引用可能阻止移除。</p><button disabled={!!busy || confirmName !== qualifiedName} onClick={() => operate('正在移除图层…', async controller => { if (confirmName !== qualifiedName) throw new Error('请输入完整的工作区:图层名称确认移除'); geoserverComplete(await write(controller, 'remove-layer', { workspace, layer_name: layer.name, confirm_name: confirmName })); if (!current(controller)) return; setNotice('已移除 ' + qualifiedName + ' 的发布。'); await catalog(controller); })}>移除发布图层</button></>}
      </>}
    </div><div><h3>发布空间数据</h3><form onSubmit={publish}>
      <label>发布方式<select aria-label="GeoServer 发布方式" value={mode} disabled={!!busy} onChange={e => { setMode(e.target.value); setShareCredentials(false); }}><option value="shapefile">Shapefile ZIP</option><option value="postgis">PostGIS 空间表</option></select></label><label>存储名称<input aria-label="GeoServer 存储名称" value={storeName} disabled={!!busy} required onChange={e => setStoreName(e.target.value)}/></label>
      {mode === 'shapefile' ? <><label>Shapefile ZIP<input aria-label="Shapefile ZIP" type="file" accept=".zip,application/zip" disabled={!!busy} onChange={e => { setError(''); try { setFile(geoserverZip(e.target.files?.[0])); } catch (e: any) { setFile(null); setError(e.message); } }}/></label><p className="gs-muted">上传单个不超过 16 MiB 的 ZIP，包含同名 .shp、.shx、.dbf 与声明实际源坐标系的 .prj；源坐标系由服务端检查。</p></> : <><label>已连接 PostGIS<select aria-label="发布用 PostGIS 连接" value={databaseId} disabled={!!busy} onChange={e => setDatabaseId(e.target.value)}><option value="">选择已连接数据库</option>{databases.map(value => <option value={value.id} key={value.id}>{value.name}</option>)}</select></label>{!databases.length && <p className="gs-muted">请先在 PostGIS 数据库窗口建立连接，再重新打开本窗口。</p>}<label>空间表<select aria-label="发布用 PostGIS 空间表" value={tableKey} disabled={!!busy} onChange={e => setTableKey(e.target.value)}><option value="">选择空间表</option>{tables.map(value => { const key = JSON.stringify([value.schema_name, value.table_name]); return <option value={key} key={key}>{value.schema_name}.{value.table_name}</option>; })}</select></label><p className="gs-muted">GeoServer 必须能访问该数据库的相同主机与端口，并将保存连接凭据。请确认网络与数据库账号权限。</p><label className="gs-stac-asset"><input aria-label="同意共享数据库凭据" type="checkbox" checked={shareCredentials} disabled={!!busy} onChange={e => setShareCredentials(e.target.checked)}/><span>同意向 GeoServer 提供并保存此数据库连接凭据</span></label></>}
      <button className="gs-primary" disabled={!!busy || !connection?.connected || !workspace || !storeName.trim() || (mode === 'shapefile' ? !file : !table || !shareCredentials)}>发布到 GeoServer</button>
    </form></div></div>
    {busy && <p role="status">{busy === 'loading' ? '正在读取服务连接…' : busy}</p>}{error && <p className="gs-error" role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
    <footer><span>工作区：{workspace || '未选择'}</span>{!docked&&<button onClick={onClose}>关闭</button>}</footer>
  </section>;
}
