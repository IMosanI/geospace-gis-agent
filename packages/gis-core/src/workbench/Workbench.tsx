import {AnalysisReportDialog} from './AnalysisReportDialog';
import {useFloatingWindow} from './useFloatingWindow';
import {catalogKey,createToolCatalog,resolveCatalogTool} from './toolCatalog.mjs';
import {TaskPanel} from './TaskPanel';
import {layerContentKey} from './layerResources.mjs';
import {TaskDiagnostics} from './TaskDiagnostics';
import {revealResult} from './resultPresentation.mjs';
import {PythonGisDialog} from './PythonGisDialog';
import {BrowserTaskQueue} from './BrowserTaskQueue';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Content, Layer, Project, Task, Tool } from './api';
import { api, download } from './api';
import { MapPane } from './MapPane';
import {FeatureInfo} from './FeatureInfo';
import {ToolboxWindow} from './ToolboxWindow';
import {RasterStyleEditor} from './RasterStyleEditor';
import {mayApplyProject} from './projectState.mjs';
import {useProjectWorkspace} from './useProjectWorkspace';
import {useWorkbenchWindows} from './useWorkbenchWindows';
import {useWorkbenchLayout} from './useWorkbenchLayout';
import {useAdaptivePoll} from './useAdaptivePoll';
import { ToolDialog } from './ToolDialog';
import { QgisCatalog } from './QgisCatalog';
import { FileImportDialog } from './FileImportDialog';
import { ProjectPackageDialog } from './ProjectPackageDialog';
import { DrawingPanel } from './DrawingPanel';
import { MapPreview } from './MapPreview';
import { QgisRunDialog } from './QgisRunDialog';
import { DatabaseDialog } from './DatabaseDialog';
import { DatabaseResult } from './DatabaseResult';
import { mapFilename } from './mapExport.mjs';
import {FeatureCommands,FeatureWorkspace,useFeatureWorkspace} from './useFeatureWorkspace';
import {SelectionActionsPanel} from './SelectionActionsPanel';
import {useAttributeEditing} from './useAttributeEditing';
import {FieldCalculator} from "./FieldCalculator";
import { AttributeTable } from './AttributeTable';
import { AttributeSelectionPanel } from './AttributeSelectionPanel';
import { LocationSelectionPanel } from './LocationSelectionPanel';
import { ModelBuilder } from './modelBuilder/ModelBuilder';
import { WorkbenchMenu } from './WorkbenchMenu';
import {OnlineSourcesDialog} from './OnlineSourcesDialog';
import {StacDialog} from './StacDialog';
import {WmsDialog,WmsStyleEditor} from './WmsDialog';
import {GeoServerDialog} from './GeoServerDialog';
import {VectorStyleEditor,VectorLegend} from './VectorStyleEditor';
import {graduatedModel} from './vectorClassification.mjs';
import { ProjectDialog } from './ProjectDialog';
import { ServiceDiagnostics } from './ServiceDiagnostics';
import { connectService } from './serviceConnection.mjs';
import { CrsDialog } from './CrsDialog';
import { PanelResize } from './PanelResize';
import {fitPanelLayout,PANEL_LIMITS,DEFAULT_PANEL_LAYOUT} from './panelLayout.mjs';
import {extensionEnabled,toolExtensionEnabled,loadExtensionSnapshot,EXTENSION_DISABLED_MESSAGE} from './extensions.mjs';

function DatabaseArtifactWindow({error,artifact,onClose}:any){
  const element=useRef<HTMLElement>(null),header=useFloatingWindow(element);
  return <section ref={element} className="gs-tool gs-database" role="dialog" aria-label="数据库任务成果"><header {...header}><span>数据库任务成果</span><button onClick={onClose}>关闭</button></header>{error?<p role="alert">{error}</p>:artifact?<DatabaseResult artifact={artifact}/>:<p>正在读取成果…</p>}</section>;
}
export function Workbench({renderAssistant}:{renderAssistant:(project:Project|null,context?:{agentDraft?:{id:string;text:string}})=>React.ReactNode}) {
  const switchingView=useRef(false),[modeChanging,setModeChanging]=useState(false);
  const [scaleTarget,setScaleTarget]=useState<HTMLSpanElement|null>(null);
  const [projects,setProjects]=useState<Project[]>([]),[tools,setTools]=useState<Tool[]>([]);
  const [extensions,setExtensions]=useState<any>(null);
  const enabled=(id:string)=>extensionEnabled(extensions,id);
  const extensionTitle=(id:string)=>enabled(id)?undefined:EXTENSION_DISABLED_MESSAGE;
  const globeEnabled=enabled('map.globe');
  const {project,setProject,contents,tasks,selected,setSelected,fit,setFit,unavailable,current,cache,versions,requested,refresh,beginProject,invalidate}=useProjectWorkspace(failure);
  const {layout,setLayout,viewportSize,viewport,table,setTable,layoutValue}=useWorkbenchLayout();
  const {windows,setWindows,search,setSearch,toolbox,setToolbox,identify,setIdentify,packageMode,setPackageMode,crsOpen,setCrsOpen,databaseOpen,setDatabaseOpen,databaseTaskId,setDatabaseTaskId,qgisAlgorithm,setQgisAlgorithm,mapPreview,setMapPreview,drawingOpen,setDrawingOpen,drawingDraft,setDrawingDraft,onlineOpen,setOnlineOpen,stacOpen,setStacOpen,wmsOpen,setWmsOpen,geoserverOpen,setGeoserverOpen,uploadFiles,setUploadFiles,rebindTarget,setRebindTarget,modelBuilderOpen,setModelBuilderOpen,authorizedBrowserRuns,setAuthorizedBrowserRuns,pythonOpen,setPythonOpen,pythonTaskId,setPythonTaskId,qgisOpen,setQgisOpen,preferred,setPreferred,resetWindows,diagnosticTaskId,setDiagnosticTaskId,databaseMode,setDatabaseMode,analysisReport,setAnalysisReport}=useWorkbenchWindows();
  const [createOpen,setCreateOpen]=useState(false),[connectionRetry,setConnectionRetry]=useState(0),[connecting,setConnecting]=useState(true);
  const [diagnosticsOpen,setDiagnosticsOpen]=useState(false),[connectionStatus,setConnectionStatus]=useState<any>(null);
  const [resultNotice,setResultNotice]=useState('');
  const [agentDraft,setAgentDraft]=useState<{id:string;text:string}>();
  const features=useFeatureWorkspace({project,contents,activeLayerId:selected,onActive:setSelected,onRefresh:refresh,onStartEdit:()=>{setDrawingOpen(false);setDrawingDraft(null);drawingHandler.current=null;},onAgent:(draft:any)=>{setAgentDraft(draft);openPanel('assistant');}});
  const [compactPanelOpen,setCompactPanelOpen]=useState(false);
  function openPanel(next:'assistant'|'style'|'tasks') {setTab(next);layoutValue('rightVisible',true);setCompactPanelOpen(true);}
  function addData(){setRebindTarget(null);upload.current?.click();}

  const [error, setError] = useState(''), [ready, setReady] = useState(false), [tab, setTab] = useState<'assistant' | 'style' | 'tasks'>('assistant');
  const [exporting,setExporting]=useState(false),mapExport=useRef<(()=>Promise<Blob>)|null>(null),exportEpoch=useRef(0),latestView=useRef<any>(null);
  const registerMapExport=useCallback((handler:(()=>Promise<Blob>)|null)=>{mapExport.current=handler;},[]);
  const [databaseArtifact,setDatabaseArtifact]=useState<any>(null),[databaseResultError,setDatabaseResultError]=useState('');
  const drawingHandler = useRef<((point: [number,number]) => void) | null>(null);
  const receiveDrawingPoint = useCallback((point: [number,number]) => { drawingHandler.current?.(point); },[]);
  const registerDrawing = useCallback((handler: ((point: [number,number]) => void) | null) => { drawingHandler.current=handler; },[]);
  const rebindUpload=useRef<HTMLInputElement>(null);
  const [styleDrafts, setStyleDrafts] = useState<Record<string, Layer['style']>>({});
  const draftStyles = useRef<Record<string, Layer['style']>>({});
  const styleTimers = useRef<Record<string, any>>({}), styleQueue = useRef<Promise<void>>(Promise.resolve());
  const upload=useRef<HTMLInputElement>(null),viewTimer=useRef<ReturnType<typeof setTimeout>|null>(null);
  if(project&&(!current.current||current.current.id!==project.id||current.current.revision<=project.revision))current.current=project;
  function failure(e:any){setError(e?.message||'GIS 服务暂时不可用');}
  async function choose(id: string) {
    setResultNotice('');setAgentDraft(undefined);resetWindows();features.cancel();drawingHandler.current=null;
    clearTimeout(viewTimer.current);Object.values(styleTimers.current).forEach(clearTimeout);styleTimers.current={};
    draftStyles.current={};setStyleDrafts({});exportEpoch.current++;setExporting(false);latestView.current=null;
    beginProject(id);setError('');
    if (id) await refresh(id);
  }
  useEffect(() => {
    let active = true;const abort=new AbortController();setConnecting(true);setReady(false);setError('');
    (async () => {
      try {
        const status = await connectService(abort.signal,{restart:connectionRetry>0,onStatus:(value:any)=>{if(active)setConnectionStatus(value);}});
        if (!active) return;
        setConnectionStatus(status);
        if (status.state !== 'ready') { setError(status.message); return; }
        const [p, t] = await Promise.all([api('GET', '/v1/projects',undefined,abort.signal,15000), api('GET', '/v1/tools',undefined,abort.signal,15000)]);
        if (!active) return; setReady(true); setProjects(p.projects); setTools(t.tools);
        const params=new URLSearchParams(window.location.search);
        const saved = params.get('project_id') || localStorage.getItem('geospace-project');
        const chosen = p.projects.find((v: Project) => v.id === saved) || p.projects[0];
        if (chosen) {await choose(chosen.id);if(params.get('panel')==='model')setModelBuilderOpen(true);}
      } catch (e:any) { if (active) { const message=e.message||'请检查本地服务'; setError('GIS 服务连接失败：'+message); setConnectionStatus({state:'unavailable',code:'connection_failed',message}); } } finally {if(active)setConnecting(false);}
    })();
    return () => { active = false;abort.abort(); invalidate(); clearTimeout(viewTimer.current); Object.values(styleTimers.current).forEach(clearTimeout); styleTimers.current = {}; };
  }, [connectionRetry]);
  useAdaptivePoll(project?.id,()=>refresh(project!.id),tasks.some(task=>['queued','running','cancelling'].includes(task.status)));
  const extensionAbort=useRef<AbortController|null>(null);
  const updateExtensions=useCallback(async()=>{
    extensionAbort.current?.abort();const controller=new AbortController();extensionAbort.current=controller;
    try{const snapshot=await loadExtensionSnapshot(controller.signal);if(!controller.signal.aborted&&snapshot)setExtensions((old:any)=>old?.revision===snapshot.revision?old:snapshot);}catch{/* Host diagnostics remain independent of GIS availability. */}
  },[]);
  useEffect(()=>{void updateExtensions();return()=>extensionAbort.current?.abort();},[updateExtensions]);
  useAdaptivePoll('extensions',updateExtensions,false,updateExtensions);
  useEffect(()=>{
    if(!ready||!extensions)return;
    let active=true;const controller=new AbortController();
    void api('GET','/v1/tools',undefined,controller.signal,15000).then(value=>{if(active&&Array.isArray(value?.tools))setTools(value.tools);}).catch(()=>{});
    return()=>{active=false;controller.abort();};
  },[ready,extensions?.revision]);
  const availableTools=useMemo(()=>tools.filter(tool=>toolExtensionEnabled(extensions,tool)),[tools,extensions]);
  const catalogTools=useMemo(()=>createToolCatalog(availableTools),[availableTools]);
  useEffect(()=>{setWindows(old=>old.filter(key=>resolveCatalogTool(catalogTools,key,availableTools)));},[availableTools,catalogTools]);
  const databaseResultId=databaseOpen&&databaseTaskId&&!enabled('data.postgis')?tasks.find(task=>task.id===databaseTaskId)?.artifact_id:null;
  useEffect(()=>{
    setDatabaseArtifact(null);setDatabaseResultError('');
    if(!databaseResultId)return;
    let active=true;const controller=new AbortController();
    void api('GET','/v1/artifacts/'+databaseResultId,undefined,controller.signal).then(value=>{if(active)setDatabaseArtifact(value);}).catch(e=>{if(active)setDatabaseResultError(e.message);});
    return()=>{active=false;controller.abort();};
  },[databaseResultId]);
  useEffect(()=>{
    if(!enabled('data.online'))setOnlineOpen(false);
    if(!enabled('data.stac'))setStacOpen(false);
    if(!enabled('map.wms'))setWmsOpen(false);
    if(!enabled('publish.geoserver'))setGeoserverOpen(false);
    if(!enabled('workflow.models'))setModelBuilderOpen(false);
    if(!enabled('workspace.packages'))setPackageMode(null);
    if(!enabled('workspace.drawing')){setDrawingOpen(false);setDrawingDraft(null);drawingHandler.current=null;}
    if(!enabled('data.postgis')&&!databaseTaskId)setDatabaseOpen(false);
    if(!enabled('qgis.processing')){setQgisOpen(false);setQgisAlgorithm(null);}
    if(!globeEnabled&&current.current?.view.mode==='3d'){clearTimeout(viewTimer.current);latestView.current=null;}
  },[extensions]);
  function create(){setCreateOpen(true);}
  async function createProject(name:string) {
    const p:Project=await api('POST','/v1/projects',{name});
    setProjects(old=>[p,...old.filter(value=>value.id!==p.id)]);
    await choose(p.id);
    if(current.current?.id!==p.id)throw new Error('工程已创建，但载入失败，请重试选择此工程');
  }
  async function prepareProjectPackage() {
    const origin=current.current?.id;if(!origin)throw new Error('请先选择工程');
    clearTimeout(viewTimer.current);Object.values(styleTimers.current).forEach(clearTimeout);styleTimers.current={};
    await styleQueue.current;
    const check=()=>{if(current.current?.id!==origin||requested.current!==origin)throw new Error('工程已切换，请重新保存工程包');};
    check();
    // Persist debounced edits before the binary download starts.
    for(const [layerId,style] of Object.entries(draftStyles.current)){
      check();const latest:Project=await api('GET','/v1/projects/'+origin);
      if(!latest.layers.some(layer=>layer.id===layerId))continue;
      const saved:Project=await api('PATCH','/v1/projects/'+origin+'/layers/'+layerId,{revision:latest.revision,style});
      check();current.current=saved;setProject(saved);
      if(draftStyles.current[layerId]===style)delete draftStyles.current[layerId];
    }
    setStyleDrafts({...draftStyles.current});check();
    const latest:Project=await api('GET','/v1/projects/'+origin);
    const {projectId:_,...camera}=latestView.current?.projectId===origin?latestView.current:{};
    const saved:Project=await api('PATCH','/v1/projects/'+origin,{revision:latest.revision,view:{...latest.view,...camera}});
    check();current.current=saved;setProject(saved);
  }
  async function changeCrs(crs:string){
    const p=current.current;if(!p)return;clearTimeout(viewTimer.current);
    const {projectId:_,...camera}=latestView.current?.projectId===p.id?latestView.current:{};const view={...p.view,...camera};
    const definition=await api('GET','/v1/crs/'+crs);
    const area=definition.area,center=view.center;
    if(area&&(center[1]<area[1]||center[1]>area[3]||(area[0]<=area[2]?(center[0]<area[0]||center[0]>area[2]):(center[0]<area[0]&&center[0]>area[2]))))throw new Error('当前地图中心不在 '+crs+' 的适用区域，请先定位到该区域的数据，再切换坐标系');
    const saved=await api('PATCH','/v1/projects/'+p.id,{revision:p.revision,view:{...view,crs}});
    if(mayApplyProject(saved,requested.current,current.current)){current.current=saved;setProject(saved);setError('');}
  }
  async function addImported(result: any) {
    const p = current.current; if (!p) return;
    const saved = await api('POST', '/v1/projects/' + p.id + '/layers', { name: result.descriptor.name, resource: result.resource });
    await refresh(p.id);
    if (requested.current === p.id) { setSelected(saved.layers.at(-1).id); setFit(saved.layers.at(-1).id); }
  }
  function startRebind(layer:Layer){if(layer.resource.kind==='wms'){if(unavailable[layer.id]?.managed||contents[layer.id]?.descriptor?.provenance?.managed_geoserver)setGeoserverOpen(true);else setWmsOpen(true);return;}setRebindTarget(layer);setUploadFiles([]);rebindUpload.current?.click();}
  async function rebindImported(result:any){
    const p=current.current,target=rebindTarget;if(!p||!target)throw new Error('工程已切换，请重新选择图层');
    const saved:Project=await api('POST','/v1/projects/'+p.id+'/layers/'+target.id+'/rebind',{revision:p.revision,expected_resource:target.resource,resource:result.resource});
    if(requested.current!==p.id)return;
    current.current=saved;setProject(saved);setIdentify(null);setTable(false);setRebindTarget(null);
    delete cache.current[target.id];delete versions.current[target.id];
    await refresh(p.id);setSelected(target.id);locate(target.id);
  }
  async function patchLayer(layer: Layer, patch: any) {
    const p = current.current; if (!p) return;
    try { await api('PATCH', '/v1/projects/' + p.id + '/layers/' + layer.id, { revision: p.revision, ...patch }); await refresh(p.id); setError(''); }
    catch (e) { failure(e); await refresh(p.id); }
  }
  function editStyle(layer: Layer, patch: Partial<Layer['style']>) {
    const origin = current.current?.id; if (!origin) return;
    const style = { ...(draftStyles.current[layer.id] || layer.style), ...patch };
    draftStyles.current[layer.id] = style; setStyleDrafts({ ...draftStyles.current }); clearTimeout(styleTimers.current[layer.id]);
    styleTimers.current[layer.id] = setTimeout(() => {
      styleQueue.current = styleQueue.current.then(async () => {
        for (let attempt = 0; attempt < 2; attempt++) {
          const p = current.current;
          if (!p || p.id !== origin || requested.current !== origin || !p.layers.some(l => l.id === layer.id)) return;
          try {
            const rasterChanged=JSON.stringify(p.layers.find(value=>value.id===layer.id)?.style.raster??null)!==JSON.stringify(style.raster??null);
            const saved = await api('PATCH', '/v1/projects/' + p.id + '/layers/' + layer.id, { revision: p.revision, style });
            if (requested.current === origin) {
              if(mayApplyProject(saved,requested.current,current.current)){current.current = saved;
              if(rasterChanged){await refresh(origin);if(versions.current[layer.id]!==layerContentKey({...layer,resource:saved.layers.find((value:Layer)=>value.id===layer.id)!.resource,style}))await refresh(origin);}else setProject(saved);}else await refresh(origin);
              if (draftStyles.current[layer.id] === style) { delete draftStyles.current[layer.id]; setStyleDrafts({ ...draftStyles.current }); }
            }
            return;
          } catch (e) { if (attempt === 0) await refresh(origin); else failure(e); }
        }
      });
    }, 350);
  }
  async function remove(layer: Layer) {
    const p = current.current; if (!p) return;
    try { await api('DELETE', '/v1/projects/' + p.id + '/layers/' + layer.id + '?revision=' + p.revision); await refresh(p.id); }
    catch (e) { failure(e); }
  }
  async function reorder(layer: Layer, delta: number) {
    const p = current.current; if (!p) return;
    const order = p.layers.map(l => l.id), index = order.indexOf(layer.id), to = index + delta; if (to < 0 || to >= order.length) return;
    [order[index], order[to]] = [order[to], order[index]];
    try { await api('PATCH', '/v1/projects/' + p.id, { revision: p.revision, layer_order: order }); await refresh(p.id); }
    catch (e) { failure(e); }
  }
  function saveView(center: [number, number], zoom: number, camera?:{bearing:number;pitch:number}) {
    if(switchingView.current||(!globeEnabled&&current.current?.view.mode==='3d'))return;
    const origin = current.current?.id;
    latestView.current={projectId:origin,center,zoom,...camera};
    clearTimeout(viewTimer.current);
    viewTimer.current = setTimeout(async () => {
      const p = current.current; if (!p || p.id !== origin || requested.current !== origin) return;
      try { const saved = await api('PATCH', '/v1/projects/' + p.id, { revision: p.revision, view: { ...p.view, center, zoom, ...camera } }); if (mayApplyProject(saved,requested.current,current.current)) { current.current = saved; setProject(saved); } }
      catch (e) { await refresh(p.id); }
    }, 500);
  }
  async function changeBasemap(basemap: 'osm'|'blank') {
    const p=current.current;if(!p)return;clearTimeout(viewTimer.current);
    const {projectId:_,...camera}=latestView.current?.projectId===p.id?latestView.current:{};const view={...p.view,...camera};
    try{const saved=await api('PATCH','/v1/projects/'+p.id,{revision:p.revision,view:{...view,basemap}});if(mayApplyProject(saved,requested.current,current.current)){current.current=saved;setProject(saved);}}catch(e){if(requested.current===p.id){failure(e);await refresh(p.id);}}
  }
  async function changeMode(mode:'2d'|'3d') {
    if(mode==='3d'&&!globeEnabled)return;
    const p=current.current;if(!p||switchingView.current||p.view.mode===mode)return;
    switchingView.current=true;setModeChanging(true);clearTimeout(viewTimer.current);setFit(null);setIdentify(null);exportEpoch.current++;setExporting(false);
    const {projectId:_,...camera}=latestView.current?.projectId===p.id?latestView.current:{};const view={...p.view,...camera,mode};
    try{
      let notice='';
      if(mode==='2d'){
        const definition=await api('GET','/v1/crs/'+view.crs),area=definition.area,center=view.center;
        if(area&&(center[1]<area[1]||center[1]>area[3]||(area[0]<=area[2]?(center[0]<area[0]||center[0]>area[2]):(center[0]<area[0]&&center[0]>area[2])))){
          notice='当前位置超出 '+view.crs+' 的适用区域，已使用 WGS84 二维地图。可以定位数据后重新选择投影。';view.crs='EPSG:4326';
        }
      }
      if(requested.current!==p.id)return;
      const saved=await api('PATCH','/v1/projects/'+p.id,{revision:current.current?.revision??p.revision,view});
      if(mayApplyProject(saved,requested.current,current.current)){current.current=saved;setProject(saved);latestView.current={projectId:p.id,center:saved.view.center,zoom:saved.view.zoom,bearing:saved.view.bearing,pitch:saved.view.pitch};setError(notice);}
    }catch(e){if(requested.current===p.id){failure(e);await refresh(p.id);}}finally{switchingView.current=false;setModeChanging(false);}
  }
  async function exportCurrentMap() {
    const p=current.current,handler=mapExport.current;if(!p||!handler||exporting)return;
    const token=++exportEpoch.current;setExporting(true);setError('');
    try{const blob=await handler();if(token!==exportEpoch.current||requested.current!==p.id)return;const url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download=mapFilename(p.name);link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){if(token===exportEpoch.current&&requested.current===p.id)failure(e);}finally{if(token===exportEpoch.current)setExporting(false);}
  }
  async function showResult(layerId:string){
    const id=current.current?.id;if(!id)return;
    setResultNotice('');
    try{
      const result=await revealResult(api,id,layerId,()=>requested.current===id);
      if(result.empty){setResultNotice('查询已完成，结果为 0 个要素；没有可显示的几何。请检查筛选条件、研究范围与源坐标系。');return;}
      await refresh(id);if(requested.current!==id)return;
      setSelected(layerId);layoutValue('leftVisible',true);locate(layerId);setError('');setCompactPanelOpen(false);
      setResultNotice('成果已显示、置顶并定位。');
    }catch(e){if(requested.current===id)failure(e);}
  }
  function locate(id: string) { setFit(null); requestAnimationFrame(() => setFit(id)); }
  const active = project?.layers.find(l => l.id === selected), content = contents[selected];
  const attributes=useAttributeEditing({projectId:project?.id,layer:active,enabled:content?.kind==='vector'&&!!connectionStatus?.service?.features?.includes('attribute_editing'),editing:!!features.edit,onApplied:features.acceptAttributes,onStart:features.beginAttributes,onFinished:features.finishAttributes});
  const displayStyle = active ? styleDrafts[active.id] || active.style : undefined;
  const renderProject=useMemo(()=>project?{...project,view:!globeEnabled&&project.view.mode==='3d'?{...project.view,mode:'2d' as const,crs:'EPSG:4326',bearing:0,pitch:0}:project.view,layers:project.layers.map(layer=>styleDrafts[layer.id]?{...layer,style:styleDrafts[layer.id]}:layer)}:null,[project,styleDrafts,globeEnabled]);
  const legend=useMemo(()=>{try{return content?.kind==='vector'&&active?.visible?graduatedModel(content.geojson,displayStyle?.classification):null;}catch{return null;}},[content,active?.visible,displayStyle?.classification]);
  const activeTaskCount=tasks.filter(task=>['queued','running','cancelling'].includes(task.status)).length;
  const compactRight=viewportSize.width<640;
  const visibleLayout=fitPanelLayout({...layout,rightVisible:!compactRight&&layout.rightVisible,tableVisible:table&&Boolean(active)},viewportSize.width,viewportSize.height);
  const rightVisible=compactRight ? compactPanelOpen&&layout.rightVisible : visibleLayout.rightVisible;
  const leftMaximum=Math.max(PANEL_LIMITS.leftWidth.min,Math.min(PANEL_LIMITS.leftWidth.max,viewportSize.width-240-(visibleLayout.rightVisible?visibleLayout.rightWidth+8:0)-8));
  const rightMaximum=Math.max(PANEL_LIMITS.rightWidth.min,Math.min(PANEL_LIMITS.rightWidth.max,viewportSize.width-240-(visibleLayout.leftVisible?visibleLayout.leftWidth+8:0)-8));
  return <main className="gs-workbench">
    <header className="gs-top"><div className="gs-brand"><strong>◎</strong><span>GIS 工作台</span></div><nav aria-label="GIS工作台菜单"><WorkbenchMenu label="工程"><button onClick={()=>setDiagnosticsOpen(true)}>GIS 服务检查</button><hr/><button onClick={create} disabled={!ready}>新建工程</button><button onClick={()=>setPackageMode('import')} disabled={!ready||!enabled('workspace.packages')||!connectionStatus?.service?.features?.includes('project_packages')} title={extensionTitle('workspace.packages')||'需要GIS服务0.11.0或更新版本'}>打开工程包…</button><button onClick={()=>setPackageMode('export')} disabled={!project||!enabled('workspace.packages')||!connectionStatus?.service?.features?.includes('project_packages')} title={extensionTitle('workspace.packages')||'将当前图层与数据打包保存（需GIS服务0.11.0或更新版本）'}>保存工程包…</button></WorkbenchMenu><WorkbenchMenu label="数据"><button onClick={()=>{setRebindTarget(null);upload.current?.click();}} disabled={!project}>添加矢量 / 栅格文件</button><button onClick={()=>setOnlineOpen(true)} disabled={!project||!enabled('data.online')} title={extensionTitle('data.online')}>在线要素服务</button><button onClick={()=>setWmsOpen(true)} disabled={!project||!connectionStatus?.service?.features?.includes('wms')||!enabled('map.wms')} title={extensionTitle('map.wms')}>GeoServer / WMS</button><button onClick={()=>setGeoserverOpen(true)} disabled={!project||!connectionStatus?.service?.features?.includes('geoserver_publishing')||!enabled('publish.geoserver')} title={extensionTitle('publish.geoserver')}>GeoServer 发布管理</button><button onClick={()=>setStacOpen(true)} disabled={!project||!connectionStatus?.service?.features?.includes('stac_pixels')||!enabled('data.stac')} title={extensionTitle('data.stac')}>STAC 遥感影像</button><button onClick={()=>{setDatabaseTaskId(undefined);setDatabaseMode('tables');setDatabaseOpen(true);}} disabled={!project||!enabled('data.postgis')} title={extensionTitle('data.postgis')}>PostGIS 数据库</button><button onClick={()=>setDrawingOpen(true)} disabled={!project||!enabled('workspace.drawing')} title={extensionTitle('workspace.drawing')}>绘制点 / 线 / 面</button><hr/><button onClick={()=>active&&download('/v1/projects/'+project!.id+'/layers/'+active.id+'/content',active.name+'.json').catch(failure)} disabled={!active||!content||content.kind==='wms'}>导出当前图层</button></WorkbenchMenu><WorkbenchMenu label="分析"><button disabled={!project||!enabled('python.gis')} onClick={()=>{setPythonTaskId(undefined);setPythonOpen(true);}}>Python GIS</button><button onClick={()=>setModelBuilderOpen(true)} disabled={!project||!enabled('workflow.models')} title={extensionTitle('workflow.models')}>模型构建器</button><button onClick={()=>setToolbox(v=>!v)} disabled={!project}>常用分析工具</button><button onClick={()=>setQgisOpen(v=>!v)} disabled={!project||!enabled('qgis.processing')} title={extensionTitle('qgis.processing')}>QGIS 工具库</button><hr/><button onClick={features.openQuery} disabled={!project||!!features.edit}>按属性选取</button><button onClick={features.openLocation} disabled={!project||!!features.edit}>按位置选取</button><button onClick={()=>setTable(v=>!v)} disabled={!active}>查看属性表</button></WorkbenchMenu><WorkbenchMenu label="选择与编辑"><FeatureCommands state={features} project={project} activeLayerId={selected} onTable={()=>setTable(true)} canSnapshot={!!connectionStatus?.service?.features?.includes("selection_snapshots")} canCalculate={content?.kind==="vector"&&!!connectionStatus?.service?.features?.includes("field_calculator")}/></WorkbenchMenu><WorkbenchMenu label="视图"><button onClick={()=>layoutValue('leftVisible',!layout.leftVisible)}>{layout.leftVisible?'隐藏图层栏':'显示图层栏'}</button><button onClick={()=>{if(rightVisible){layoutValue('rightVisible',false);setCompactPanelOpen(false);}else openPanel('assistant');}}>{rightVisible?'隐藏助手栏':'显示助手栏'}</button><button disabled={!active} onClick={()=>setTable(!table)}>{table?'隐藏属性表':'显示属性表'}</button><hr/><button onClick={()=>changeMode('2d')} disabled={!project||modeChanging}>二维地图</button><button onClick={()=>changeMode('3d')} disabled={!project||modeChanging||!globeEnabled} title={extensionTitle('map.globe')}>三维地球</button><button onClick={()=>setCrsOpen(true)} disabled={!project||renderProject?.view.mode==='3d'}>二维地图坐标系</button><button onClick={()=>setLayout({...DEFAULT_PANEL_LAYOUT})}>恢复默认布局</button></WorkbenchMenu><WorkbenchMenu label="制图"><button onClick={()=>{const id=content?.kind==='raster'?'map.raster':'map.thematic';setWindows(v=>v.includes(id)?v:[...v,id]);}} disabled={!active||!enabled('map.cartography')} title={extensionTitle('map.cartography')}>制作专题地图</button><button onClick={exportCurrentMap} disabled={!project||exporting}>{exporting?'正在导出…':'导出当前视图 PNG'}</button></WorkbenchMenu></nav><span className={'gs-connection ' + (ready ? 'online' : '')}>{ready ? 'GIS 服务在线' : connecting?'正在连接 GIS 服务…':'GIS 服务未连接'}</span>{!ready&&!connecting&&<button onClick={()=>setConnectionRetry(v=>v+1)}>重新连接</button>}</header>
    <div className="gs-projectbar">
      <select aria-label="选择GIS工程" value={project?.id || ''} onChange={e=>void choose(e.target.value)}><option value="">选择工程</option>{projects.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select>
      <button onClick={create} disabled={!ready}>新建工程</button>
      <div className="gs-quick-actions" role="group" aria-label="常用操作">
        <button className="gs-primary" onClick={addData} disabled={!project}>＋ 添加数据</button>
        <button onClick={()=>setToolbox(true)} disabled={!project}>分析工具</button>
        <button onClick={()=>setModelBuilderOpen(true)} disabled={!project||!enabled('workflow.models')} title={extensionTitle('workflow.models')}>分析模型</button>
        <button onClick={()=>openPanel('tasks')} disabled={!project} aria-pressed={rightVisible&&tab==='tasks'}>任务与成果{activeTaskCount>0&&<b className="gs-task-count">{activeTaskCount}</b>}</button>
      </div>
      {project&&<WorkbenchMenu label="地图设置"><label>底图 <select aria-label="选择底图" value={project.view.basemap} onChange={e=>changeBasemap(e.target.value as 'osm'|'blank')}><option value="osm">OpenStreetMap</option><option value="blank">空白底图</option></select></label><label>视图 <select aria-label="选择二维或三维地图" disabled={modeChanging} value={renderProject?.view.mode||'2d'} onChange={e=>changeMode(e.target.value as '2d'|'3d')}><option value="2d">二维地图</option><option value="3d" disabled={!globeEnabled}>三维地球</option></select></label><button onClick={()=>setCrsOpen(true)} disabled={renderProject?.view.mode==='3d'} aria-label="地图显示坐标系">{renderProject?.view.mode==='3d'?'WGS84 · 三维地球':renderProject?.view.crs||'EPSG:3857'}</button></WorkbenchMenu>}
      <button className="gs-panel-toggle" aria-label="切换图层栏" aria-pressed={visibleLayout.leftVisible} onClick={()=>layoutValue('leftVisible',!visibleLayout.leftVisible)}>图层</button>
      <button className="gs-panel-toggle" aria-label="切换GIS助手栏" aria-pressed={rightVisible} onClick={()=>{if(rightVisible){layoutValue('rightVisible',false);setCompactPanelOpen(false);}else openPanel('assistant');}}>助手</button>
      <span className="gs-project-save">{project?project.layers.length+' 个图层 · 自动保存工程':'先新建或选择工程'}</span>
    </div>
    {error && <div className="gs-banner" role="alert"><span>{error}</span><button aria-label="关闭错误提示" onClick={() => setError('')}>×</button></div>}
    {project&&<BrowserTaskQueue key={'BrowserTaskQueue:'+project.id} project={project} tasks={tasks} authorizedRuns={authorizedBrowserRuns} onChanged={()=>void refresh(project.id)}/>}
    <div className="gs-viewport" ref={viewport}><div className="gs-body">
      <>{visibleLayout.leftVisible&&<><aside className="gs-layers" style={{width:visibleLayout.leftWidth}}><div className="gs-panel-header"><h2>图层</h2><button className="gs-panel-close" aria-label="隐藏图层栏" onClick={()=>layoutValue('leftVisible',false)}>×</button></div>{!project?.layers.length && <p className="gs-empty">添加矢量或栅格数据，选择工具开始分析。</p>}{project?.layers.map((layer, index) => <div className={'gs-layer ' + (selected === layer.id ? 'selected' : '')} key={layer.id}>
        <div><input aria-label={layer.name + '可见性'} type="checkbox" checked={layer.visible} onChange={e => void patchLayer(layer, { visible: e.target.checked })} /><button className="gs-layername" onClick={() => setSelected(layer.id)}>{layer.name}</button><span className="gs-swatch" style={{ background: layer.style.color }} /></div>
        {selected === layer.id && <div className="gs-layer-actions"><button disabled={!contents[layer.id]} onClick={() => locate(layer.id)}>定位</button><button onClick={() => { openPanel('style'); }}>样式</button><button disabled={!contents[layer.id]||layer.resource.kind==='wms'} onClick={() => setTable(true)}>属性</button><button disabled={!connectionStatus?.service?.features?.includes('layer_resource_rebind')} onClick={()=>startRebind(layer)}>重新绑定</button><button aria-label={'上移图层：'+layer.name} onClick={() => void reorder(layer, -1)} disabled={!index}>↑</button><button aria-label={'下移图层：'+layer.name} onClick={() => void reorder(layer, 1)} disabled={index === project.layers.length - 1}>↓</button><button onClick={() => void remove(layer)}>移除</button></div>}
        <small>{unavailable[layer.id]?(unavailable[layer.id].status==='disconnected'?'WMS已断开':unavailable[layer.id].status==='version_mismatch'?'源数据已改变':unavailable[layer.id].status==='missing'?'缺少源数据':'源数据加载失败'):(layer.resource.kind==='wms'?'WMS 在线地图':contents[layer.id]?.kind === 'raster' ? '栅格' : '矢量')}{contents[layer.id]?.descriptor?.feature_count !== undefined ? ' · ' + contents[layer.id].descriptor.feature_count + ' 要素' : ''}</small>{unavailable[layer.id]&&<p className="gs-source-warning" role="status">{layer.resource.kind==='wms'?(unavailable[layer.id].reason||'WMS服务已断开，请管理连接并重新连接。'):'此图层暂不可用，请选择文件重新绑定。'}<button onClick={()=>startRebind(layer)} disabled={!connectionStatus?.service?.features?.includes('layer_resource_rebind')}>{layer.resource.kind==='wms'?'管理WMS连接':'选择源文件…'}</button>{layer.style.classification&&<button onClick={()=>void patchLayer(layer,{style:{...layer.style,classification:null}})}>恢复单色样式</button>}</p>}
      </div>)}<div className="gs-layer-footer"><button onClick={() => {setRebindTarget(null);upload.current?.click();}} disabled={!project}>＋ 添加数据</button></div></aside><PanelResize axis="horizontal" label="调整图层栏宽度" value={visibleLayout.leftWidth} min={PANEL_LIMITS.leftWidth.min} max={leftMaximum} defaultValue={DEFAULT_PANEL_LAYOUT.leftWidth} onChange={value=>layoutValue('leftWidth',value)}/></>}</>
      <section className="gs-center">{project ? <MapPane selection={features.selection} onSelectFeatures={features.select} onMapContext={features.openContext} selectionMode={features.mode} activeLayerId={selected} featureEdit={!!features.edit} editedFeatures={features.changes} onGeometryEdit={features.geometry} project={renderProject!} contents={contents} fit={fit} onView={saveView} onIdentify={setIdentify} onError={setError} onRegisterExport={registerMapExport} scaleTarget={scaleTarget} draft={drawingDraft} onDrawPoint={drawingOpen && enabled('workspace.drawing') ? receiveDrawingPoint : undefined} /> : <div className="gs-start"><span>GEOSPACE / GIS</span><h1>从一个地图工程开始</h1><p>把数据、分析过程和成果保存在同一个工程中。</p><ol className="gs-start-steps"><li><strong>创建工程</strong><span>为这次地理分析起个名字</span></li><li><strong>添加数据</strong><span>导入矢量、栅格文件，或连接在线服务</span></li><li><strong>分析与查看成果</strong><span>选择工具或向助手描述目标，在“任务与成果”查看结果</span></li></ol><button className="gs-primary" onClick={create} disabled={!ready}>{connecting?'正在连接 GIS 服务…':'新建工程'}</button>{!ready&&!connecting&&<button onClick={()=>setDiagnosticsOpen(true)}>检查服务连接</button>}</div>}
        <FeatureWorkspace canCalculate={content?.kind==="vector"&&!!connectionStatus?.service?.features?.includes("field_calculator")} canSnapshot={!!connectionStatus?.service?.features?.includes('selection_snapshots')} canEdit={!!connectionStatus?.service?.features?.includes('feature_edits')} state={features} project={project} contents={contents} activeLayerId={selected} onTable={()=>setTable(true)}/>
        {project&&!project.layers.length&&!drawingOpen&&<section className="gs-map-onboarding" aria-label="空工程引导"><small>下一步 · 添加空间数据</small><h2>让地图有内容</h2><p>导入 GeoJSON、Shapefile 或 GeoTIFF。添加后即可定位、调整样式和开始分析。</p><div><button className="gs-primary" onClick={addData}>选择本地文件</button>{enabled('data.online')&&<button onClick={()=>setOnlineOpen(true)}>连接在线数据</button>}</div><small>Shapefile 可多选配套文件，或直接选择 ZIP。</small></section>}
        {legend&&<div className="gs-map-legend"><span>{active?.name}</span><VectorLegend model={legend} compact/></div>}
      </section>
      <>{rightVisible&&!compactRight&&<PanelResize axis="horizontal" direction={-1} label="调整助手栏宽度" value={visibleLayout.rightWidth} min={PANEL_LIMITS.rightWidth.min} max={rightMaximum} defaultValue={DEFAULT_PANEL_LAYOUT.rightWidth} onChange={value=>layoutValue('rightWidth',value)}/>}<aside className={'gs-right gs-right-conversation'+(compactRight?' gs-right-overlay':'')} style={{width:compactRight?Math.min(360,Math.max(200,viewportSize.width-24)):visibleLayout.rightWidth,display:rightVisible?'flex':'none'}}><div className="gs-tabs" role="group" aria-label="工作面板"><button aria-pressed={tab==='assistant'} className={tab==='assistant'?'active':''} onClick={()=>setTab('assistant')}>GIS 助手</button><button aria-pressed={tab==='tasks'} className={tab==='tasks'?'active':''} onClick={()=>setTab('tasks')}>任务与成果</button><button aria-pressed={tab==='style'} className={tab==='style'?'active':''} onClick={()=>setTab('style')}>图层样式</button><button className="gs-panel-close" aria-label="隐藏GIS助手栏" onClick={()=>{layoutValue('rightVisible',false);setCompactPanelOpen(false);}}>×</button></div>
        <div className="gs-assistant-content" hidden={tab!=='assistant'}>{enabled('assistant.gis')?renderAssistant(project,{agentDraft}):<p className="gs-muted">{EXTENSION_DISABLED_MESSAGE}</p>}</div>
        <div className="gs-tasks-content" hidden={tab!=='tasks'}>{project?<TaskPanel key={'TaskPanel:'+project.id} tasks={tasks} tools={tools} contents={contents} notice={resultNotice} pythonEnabled={enabled('python.gis')} onResult={id=>void showResult(id)} onDiagnostics={setDiagnosticTaskId} onReport={setAnalysisReport} onPython={id=>{setPythonTaskId(id);setPythonOpen(true);}} onTable={id=>{setDatabaseTaskId(id);setDatabaseOpen(true);}} onMap={setMapPreview} onDownload={task=>void download('/v1/artifacts/'+task.artifact_id,(task.request.output_name||'GIS成果')+'.json').catch(failure)} onCancel={async id=>{const origin=project.id;await api('POST','/v1/projects/'+origin+'/tasks/'+id+'/cancel');if(requested.current===origin)await refresh(origin);}}/>:<p className="gs-empty">新建或选择工程后，在这里查看任务与成果。</p>}</div>
        {tab==='style'&&(active ? <div className="gs-style"><h2>{active.name}</h2>{!content?<p className="gs-muted">源数据不可用，请重新绑定后编辑样式。</p>:content.kind==='raster'?<RasterStyleEditor descriptor={content.descriptor} value={displayStyle?.raster} opacity={displayStyle!.opacity} onChange={patch=>editStyle(active,patch)}/>:content.kind==='wms'?<WmsStyleEditor descriptor={content.descriptor} value={displayStyle} onChange={patch=>editStyle(active,patch)}/>:<VectorStyleEditor geojson={content.geojson} value={displayStyle} onChange={patch=>editStyle(active,patch)}/>}</div> : <p className="gs-empty">先选择一个图层。</p>)}
      </aside></>
    </div>
    {visibleLayout.tableVisible && active && content && content.kind!=='wms' && <AttributeTable resourceKey={JSON.stringify(active.resource)} onAttributeEdit={content.kind==='vector'&&connectionStatus?.service?.features?.includes('attribute_editing')?attributes.apply:undefined} editHistory={attributes.history} attributeBusy={attributes.busy} attributeError={attributes.error} onCalculate={connectionStatus?.service?.features?.includes("field_calculator")?()=>features.openCalculation(active.id):undefined} onExport={()=>features.openSelectionAction("export")} onAnalyze={()=>features.openSelectionAction("analyze")} canSnapshot={!!connectionStatus?.service?.features?.includes("selection_snapshots")} selectedIndices={features.selection.filter((h:any)=>h.layerId===active.id).map((h:any)=>h.index)} onSelectionChange={(indices:number[])=>features.selectLayer(active.id,indices)} selectionDisabled={!!features.edit} onQuery={features.openQuery} onLocation={features.openLocation} key={active.id} name={active.name} geojson={content?.geojson} kind={content?.kind||'vector'} onClose={()=>setTable(false)} height={visibleLayout.tableHeight} maxHeight={Math.min(640,viewportSize.height-120)} onHeightChange={value=>layoutValue('tableHeight',value)}/>}
    </div>
    <footer className="gs-status"><span>{active ? active.name : '未选择图层'}</span><button className="gs-task-status" disabled={!project} onClick={()=>openPanel('tasks')}>{activeTaskCount} 项活动任务 · 查看进度</button><span className="gs-map-scale" ref={setScaleTarget} aria-label="地图比例尺"/><span>{renderProject?.view.mode==='3d'?'三维地球 EPSG:4326':('二维地图 '+(renderProject?.view.crs||'EPSG:3857'))} · 分析使用明确单位</span></footer>
    <input ref={upload} type="file" multiple accept=".shp,.shx,.dbf,.prj,.cpg,.qpj,.qix,.sbn,.sbx,.geojson,.json,.gpkg,.kml,.gml,.gpx,.fgb,.csv,.zip,.tif,.tiff,.img,.jp2,.dem,.asc" hidden onChange={e => { setUploadFiles(Array.from(e.target.files||[])); e.target.value = ''; }} />
    <input ref={rebindUpload} aria-label="选择重新绑定的源文件" type="file" multiple accept=".shp,.shx,.dbf,.prj,.cpg,.geojson,.json,.gpkg,.kml,.gml,.gpx,.fgb,.csv,.zip,.tif,.tiff,.img,.jp2,.dem,.asc" hidden onChange={e=>{setUploadFiles(Array.from(e.target.files||[]));e.target.value='';}}/>
  <div className="gs-window-layer" aria-label="工作台浮动窗口">
    {project&&features.calculationAction&&<FieldCalculator key={features.calculationAction.id} action={features.calculationAction} project={project} contents={contents} editing={!!features.edit} onClose={()=>features.setCalculationAction(null)} onApplied={features.acceptAttributes} onStart={features.beginAttributes} onFinished={features.finishAttributes}/>}
    {project&&features.selectionAction&&<SelectionActionsPanel key={'selection:'+project.id+':'+features.selectionAction.id} action={features.selectionAction} project={project} contents={contents} tools={availableTools} editing={!!features.edit} onClose={()=>features.setSelectionAction(null)} onAccepted={async(receipt:any,show:boolean)=>{const id=project.id;await refresh(id);if(requested.current===id&&show){setSelected(receipt.layer_id);setTable(true);}}}/>}
    {project&&features.locationOpen&&<LocationSelectionPanel key={'location:'+project.id} project={project} contents={contents} activeLayerId={selected} selection={features.selection} editing={!!features.edit} onApply={features.selectLayer} onClose={()=>features.setLocationOpen(false)} onTable={layerId=>{setSelected(layerId);setTable(true);}}/>}
    {project&&features.queryOpen&&<AttributeSelectionPanel key={project.id} project={project} contents={contents} activeLayerId={selected} selection={features.selection} editing={!!features.edit} onApply={features.selectLayer} onClose={()=>features.setQueryOpen(false)} onTable={layerId=>{setSelected(layerId);setTable(true);}}/>}
    {identify&&<FeatureInfo value={identify} onClose={()=>setIdentify(null)}/>}
    {toolbox&&<ToolboxWindow tools={availableTools} search={search} onSearch={setSearch} onClose={()=>setToolbox(false)} onRun={tool=>{if(tool.id.startsWith('python.'))setPythonOpen(true);else if(tool.id==='qgis.run')setQgisOpen(true);else if(tool.id.startsWith('db.')){setDatabaseTaskId(undefined);setDatabaseMode(tool.id==='db.query'?'query':'tables');setDatabaseOpen(true);}else {const key=catalogKey(tool);setWindows(values=>values.includes(key)?values:[...values,key]);}}}/>}
    {project && windows.map((id,index)=>{const tool=resolveCatalogTool(catalogTools,id,availableTools);return tool?<ToolDialog key={id} offset={index} initialLayerId={selected} defaultImplementation={preferred[tool.id]} tool={tool} project={project} contents={contents} onClose={()=>setWindows(v=>v.filter(k=>k!==id))} onAccepted={()=>void refresh(project.id)}/>:null;})}
    {drawingOpen && enabled('workspace.drawing') && project && <DrawingPanel projectId={project.id} onClose={() => { setDrawingOpen(false); setDrawingDraft(null); drawingHandler.current=null; }} onRegisterHandler={registerDrawing} onPreview={setDrawingDraft} onSaved={async receipt => { await refresh(receipt.project_id); if (requested.current === receipt.project_id) { setSelected(receipt.layer_id); locate(receipt.layer_id); } }} />}
    {uploadFiles.length > 0 && project && <FileImportDialog key={project.id + uploadFiles.map(file=>file.name).join(',')} files={uploadFiles} rebindName={rebindTarget?.name} onClose={() => {setUploadFiles([]);setRebindTarget(null);}} onImported={rebindTarget?rebindImported:addImported} />}
    {qgisOpen && enabled('qgis.processing') && <QgisCatalog onRun={setQgisAlgorithm} onClose={() => setQgisOpen(false)} onBuffer={() => { setPreferred(v => ({ ...v, 'vector.buffer': 'qgis' })); setWindows(v => v.includes('vector.buffer') ? v : [...v, 'vector.buffer']); setQgisOpen(false); }} />}
    {modelBuilderOpen&&enabled('workflow.models')&&project&&<ModelBuilder key={'ModelBuilder:'+project.id} project={project} contents={contents} onAuthorizeBrowserRun={(id:string)=>setAuthorizedBrowserRuns(old=>new Set([...old,id]))} onClose={()=>setModelBuilderOpen(false)} onAccepted={()=>void refresh(project.id)} onShowResult={showResult}/>}
  {analysisReport&&<AnalysisReportDialog artifactId={analysisReport} onClose={()=>setAnalysisReport(null)}/>}
  {diagnosticTaskId&&project&&<TaskDiagnostics projectId={project.id} taskId={diagnosticTaskId} onClose={()=>setDiagnosticTaskId(null)}/>}
  {diagnosticsOpen&&<ServiceDiagnostics status={connectionStatus} connecting={connecting} onCheck={()=>setConnectionRetry(value=>value+1)} onClose={()=>setDiagnosticsOpen(false)}/>}
  {onlineOpen&&enabled('data.online')&&project&&<OnlineSourcesDialog key={'OnlineSourcesDialog:'+project.id} projectId={project.id} onClose={()=>setOnlineOpen(false)} onImported={async receipt=>{if(requested.current!==receipt.project_id)return;await refresh(receipt.project_id);if(requested.current===receipt.project_id){setSelected(receipt.layer_id);locate(receipt.layer_id);}}}/>}
  {wmsOpen&&enabled('map.wms')&&project&&<WmsDialog key={'WmsDialog:'+project.id} projectId={project.id} onClose={()=>setWmsOpen(false)} onConnectionChanged={()=>refresh(project.id)} onImported={async receipt=>{if(requested.current!==receipt.project_id)return;await refresh(receipt.project_id);if(requested.current===receipt.project_id){setSelected(receipt.layer_id);if(!project.layers.length)locate(receipt.layer_id);}}}/>}
  {geoserverOpen&&enabled('publish.geoserver')&&project&&<GeoServerDialog key={'GeoServerDialog:'+project.id} projectId={project.id} onClose={()=>setGeoserverOpen(false)} onConnectionChanged={()=>refresh(project.id)} onImported={async receipt=>{if(requested.current!==receipt.project_id)return;await refresh(receipt.project_id);if(requested.current===receipt.project_id){setSelected(receipt.layer_id);locate(receipt.layer_id);}}}/>}
  {stacOpen&&enabled('data.stac')&&project&&<StacDialog key={'StacDialog:'+project.id} projectId={project.id} onClose={()=>setStacOpen(false)} onImported={async receipt=>{if(requested.current!==receipt.project_id)return;await refresh(receipt.project_id);if(requested.current===receipt.project_id){setSelected(receipt.layer_id);locate(receipt.layer_id);}}}/>}
  {pythonOpen&&project&&enabled('python.gis')&&<PythonGisDialog key={'python:'+project.id} project={project} contents={contents} tasks={tasks} initialTaskId={pythonTaskId} onClose={()=>setPythonOpen(false)} onChanged={()=>refresh(project.id)}/>}
  {packageMode&&enabled('workspace.packages')&&<ProjectPackageDialog mode={packageMode} project={project} onClose={()=>setPackageMode(null)} onBeforeExport={prepareProjectPackage} onImported={async receipt=>{setProjects(old=>[receipt.project,...old.filter(value=>value.id!==receipt.project.id)]);await choose(receipt.project.id);if(current.current?.id!==receipt.project.id)throw new Error('工程已导入，请从工程列表重新打开');}}/>}
  {createOpen&&<ProjectDialog onCreate={createProject} onClose={()=>setCreateOpen(false)}/>}
  {crsOpen&&project&&<CrsDialog key={'CrsDialog:'+project.id} current={project.view.crs||'EPSG:3857'} onApply={changeCrs} onClose={()=>setCrsOpen(false)}/>}
  {databaseOpen && enabled('data.postgis') && project && <DatabaseDialog key={project.id+String(databaseTaskId)+databaseMode} initialMode={databaseMode} project={project} tasks={tasks} initialTaskId={databaseTaskId} onClose={()=>setDatabaseOpen(false)} onAccepted={()=>refresh(project.id)}/>}
  {databaseOpen&&!enabled('data.postgis')&&databaseTaskId&&<DatabaseArtifactWindow error={databaseResultError} artifact={databaseArtifact} onClose={()=>setDatabaseOpen(false)}/>}
  {mapPreview && <MapPreview artifactId={mapPreview} onClose={() => setMapPreview(null)} />}{qgisAlgorithm && enabled('qgis.processing') && project && <QgisRunDialog algorithmId={qgisAlgorithm} project={project} contents={contents} initialLayerId={selected} onClose={()=>setQgisAlgorithm(null)} onAccepted={()=>refresh(project.id)} />}</div></main>;
}
