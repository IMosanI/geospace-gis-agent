import {AnalysisReportDialog} from './AnalysisReportDialog';
import {useFloatingWindow} from './useFloatingWindow';
import {catalogKey,createToolCatalog,resolveCatalogTool} from './toolCatalog.mjs';
import {TaskPanel} from './TaskPanel';
import {LayerList} from './LayerList';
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
import {CartographyDialog} from './CartographyDialog';
import {WorkbenchSidebar, workspaceFromSearch, workspaceTitle} from './WorkbenchSidebar';
import type {WorkspaceId} from './WorkbenchSidebar';
import {DataHubWorkspace, Dock, WorkspaceMessage, useDockedPanel} from './WorkspaceViews';
import {ToolboxWindow} from './ToolboxWindow';
import {ImageryWorkspace} from './ImageryWorkspace';
import {mapLayerKey} from './stableMapLayers.mjs';
import {RasterLegend} from './RasterLegend';
import type {RasterLegendData} from './RasterLegend';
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
import {ModelConfirmation} from './modelBuilder/ModelConfirmation';
import { ModelBuilder } from './modelBuilder/ModelBuilder';
import { WorkbenchMenu } from './WorkbenchMenu';
import {OnlineSourcesDialog} from './OnlineSourcesDialog';
import {EarthEngineWorkspace} from './EarthEngineWorkspace';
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
  const docked=useDockedPanel();
  const element=useRef<HTMLElement>(null),header=useFloatingWindow(element);
  return <section ref={element} className="gs-tool gs-database" role={docked?'region':'dialog'} data-workspace-panel={docked||undefined} aria-label="数据库任务成果"><header {...header}><span>数据库任务成果</span>{!docked&&<button onClick={onClose}>关闭</button>}</header>{error?<p role="alert">{error}</p>:artifact?<DatabaseResult artifact={artifact}/>:<p>正在读取成果…</p>}</section>;
}
export type AssistantDraft={id:string;text?:string;references?:{project_id:string;type:'selection';id:string;version:string;name:string;indices:number[]}[]};
export function Workbench({renderAssistant, host='dsh', extensionsPanel, modelSettings}:{
  renderAssistant:(project:Project|null,context?:{agentDraft?:AssistantDraft})=>React.ReactNode;
  host?:'web'|'dsh'; extensionsPanel?:(onChanged:()=>void)=>React.ReactNode; modelSettings?:React.ReactNode;
}) {
  const [workspace,setWorkspace]=useState<WorkspaceId>(()=>workspaceFromSearch(window.location.search,!!modelSettings));
  const [visited,setVisited]=useState(()=>new Set<WorkspaceId>([workspace]));
  const [dataSource,setDataSource]=useState('layers');
  const [mapToolId,setMapToolId]=useState('map.thematic');
  const [renderTaskId,setRenderTaskId]=useState<string|null>(null);
  const [selectionFit,setSelectionFit]=useState(0);
  const [rasterLegends,setRasterLegends]=useState<Record<string,{key:string;data:RasterLegendData}>>({});
  const reportRasterLegend=useCallback((id:string,key:string,data:RasterLegendData)=>{
    setRasterLegends(previous=>({...previous,[id]:{key,data}}));
  },[]);
  const [layersOverlay,setLayersOverlay]=useState(false);
  const coordinateTarget=useRef<HTMLSpanElement>(null);
  const reportCoordinates=useCallback((value:string)=>{if(coordinateTarget.current)coordinateTarget.current.textContent=value;},[]);
  const shell=useRef<HTMLElement>(null);
  const onMap=workspace==='map';
  function navigate(next:WorkspaceId){
    setWorkspace(next);
    setVisited(old=>old.has(next)?old:new Set([...old,next]));
    if(host==='web'){
      const url=new URL(window.location.href);
      url.searchParams.delete('panel');
      if(next==='map')url.searchParams.delete('workspace');else url.searchParams.set('workspace',next);
      window.history.replaceState(window.history.state,'',url);
    }
  }
  function openData(source:string){setDataSource(source);navigate('data');}
  const switchingView=useRef(false),[modeChanging,setModeChanging]=useState(false);
  const [scaleTarget,setScaleTarget]=useState<HTMLSpanElement|null>(null);
  const [projects,setProjects]=useState<Project[]>([]),[tools,setTools]=useState<Tool[]>([]);
  const [extensions,setExtensions]=useState<any>(null);
  const enabled=(id:string)=>extensionEnabled(extensions,id);
  const globeEnabled=enabled('map.globe');
  const {project,setProject,contents,tasks,selected,setSelected,fit,setFit,unavailable,current,cache,versions,requested,refresh,beginProject,invalidate}=useProjectWorkspace(failure);
  const {layout,setLayout,viewportSize,viewport,table,setTable,layoutValue}=useWorkbenchLayout();
  const {windows,setWindows,search,setSearch,toolbox,setToolbox,identify,setIdentify,packageMode,setPackageMode,crsOpen,setCrsOpen,databaseOpen,setDatabaseOpen,databaseTaskId,setDatabaseTaskId,qgisAlgorithm,setQgisAlgorithm,mapPreview,setMapPreview,drawingOpen,setDrawingOpen,drawingDraft,setDrawingDraft,onlineOpen,setOnlineOpen,stacOpen,setStacOpen,wmsOpen,setWmsOpen,geoserverOpen,setGeoserverOpen,uploadFiles,setUploadFiles,rebindTarget,setRebindTarget,modelBuilderOpen,setModelBuilderOpen,authorizedBrowserRuns,setAuthorizedBrowserRuns,pythonOpen,setPythonOpen,pythonTaskId,setPythonTaskId,qgisOpen,setQgisOpen,preferred,setPreferred,resetWindows,diagnosticTaskId,setDiagnosticTaskId,databaseMode,setDatabaseMode,analysisReport,setAnalysisReport}=useWorkbenchWindows();
  const [createOpen,setCreateOpen]=useState(false),[connectionRetry,setConnectionRetry]=useState(0),[connecting,setConnecting]=useState(true);
  const [diagnosticsOpen,setDiagnosticsOpen]=useState(false),[connectionStatus,setConnectionStatus]=useState<any>(null);
  const [resultNotice,setResultNotice]=useState('');
  const [taskFocus,setTaskFocus]=useState<{id:string}>();
  function viewSubmittedTask(id: string) {
    setTaskFocus({id});
    navigate('tasks');
    if (project) void refresh(project.id);
  }
  const [agentDraft,setAgentDraft]=useState<AssistantDraft>();
  const features=useFeatureWorkspace({project,contents,activeLayerId:selected,onActive:setSelected,onRefresh:refresh,onStartEdit:()=>{setDrawingOpen(false);setDrawingDraft(null);drawingHandler.current=null;},onAgent:(draft:any)=>{setAgentDraft(draft);openAssistant();}});
  const [error, setError] = useState(''), [ready, setReady] = useState(false);
  const [styleOpen, setStyleOpen] = useState(false);
  function openAssistant(){layoutValue('rightVisible',true);}
  function closeAssistant(){layoutValue('rightVisible',false);}
  function toggleAssistant(){layoutValue('rightVisible',!layout.rightVisible);}
  useEffect(()=>{
    const shortcut=(event:KeyboardEvent)=>{
      if(!shell.current?.contains(document.activeElement)||event.defaultPrevented)return;
      if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='j'){event.preventDefault();toggleAssistant();}
      if(event.key==='Escape'&&!(event.target instanceof HTMLElement&&event.target.closest('dialog,[role=dialog],details[open]'))){
        if(layout.rightVisible){closeAssistant();return;}
        if(onMap&&styleOpen){setStyleOpen(false);return;}
        if(onMap&&features.panel&&!features.busy){features.setPanel(false);return;}
        if(onMap&&features.mode==='box')features.setMode('click');
      }
    };
    document.addEventListener('keydown',shortcut);
    return()=>document.removeEventListener('keydown',shortcut);
  },[layout.rightVisible,styleOpen,onMap,features.mode,features.panel,features.busy]);
  function addData(){setRebindTarget(null);upload.current?.click();}

  const [exporting,setExporting]=useState(false),mapExport=useRef<(()=>Promise<Blob>)|null>(null),exportEpoch=useRef(0),latestView=useRef<any>(null);
  const registerMapExport=useCallback((handler:(()=>Promise<Blob>)|null)=>{mapExport.current=handler;},[]);
  const [databaseArtifact,setDatabaseArtifact]=useState<any>(null),[databaseResultError,setDatabaseResultError]=useState('');
  const drawingHandler = useRef<((point: [number,number]) => void) | null>(null);
  const receiveDrawingPoint = useCallback((point: [number,number]) => { drawingHandler.current?.(point); },[]);
  const registerDrawing = useCallback((handler: ((point: [number,number]) => void) | null) => { drawingHandler.current=handler; },[]);
  const rebindUpload=useRef<HTMLInputElement>(null);
  const [styleDrafts, setStyleDrafts] = useState<Record<string, Layer['style']>>({});
  const draftStyles = useRef<Record<string, Layer['style']>>({});
  const styleTimers = useRef<Record<string, ReturnType<typeof setTimeout>>>({});
  const styleQueue = useRef<Promise<void>>(Promise.resolve());
  const switchingProject = useRef(false);
  const [styleSaveError,setStyleSaveError] = useState('');
  const [flushingStyles,setFlushingStyles] = useState(false);
  const upload=useRef<HTMLInputElement>(null),viewTimer=useRef<ReturnType<typeof setTimeout>|null>(null);
  if(project&&(!current.current||current.current.id!==project.id||current.current.revision<=project.revision))current.current=project;
  function failure(e:any){setError(e?.message||'GIS 服务暂时不可用');}
  async function choose(id: string) {
    if (switchingProject.current) return;
    switchingProject.current = true;
    const origin = current.current?.id;
    try {
      if (origin && Object.keys(draftStyles.current).length) {
        try { await flushStyles(origin); }
        catch { setError('图层样式尚未保存，已留在当前工程。请在样式面板重试，或重新选择目标工程。'); return; }
      }
      setResultNotice('');setTaskFocus(undefined);setAgentDraft(undefined);setStyleOpen(false);setRasterLegends({});setRenderTaskId(null);setSelectionFit(0);resetWindows();features.cancel();drawingHandler.current=null;
      clearTimeout(viewTimer.current);
      setStyleSaveError('');exportEpoch.current++;setExporting(false);latestView.current=null;
      beginProject(id);setError('');
      if (id) await refresh(id);
    } finally { switchingProject.current = false; }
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
        if (chosen) await choose(chosen.id);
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
  const databaseResultId=databaseOpen&&databaseTaskId?tasks.find(task=>task.id===databaseTaskId)?.artifact_id:null;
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
    setDataSource(source=>{
      const extension:Record<string,string>={online:'data.online',stac:'data.stac',wms:'map.wms',geoserver:'publish.geoserver',postgis:'data.postgis',gee:'earthengine.cloud'};
      return extension[source]&&!enabled(extension[source])?'layers':source;
    });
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
    clearTimeout(viewTimer.current);
    await flushStyles(origin);
    const check=()=>{if(current.current?.id!==origin||requested.current!==origin)throw new Error('工程已切换，请重新保存工程包');};
    check();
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
  function startRebind(layer:Layer){if(layer.resource.kind==='wms'){openData(unavailable[layer.id]?.managed||contents[layer.id]?.descriptor?.provenance?.managed_geoserver?'geoserver':'wms');return;}setRebindTarget(layer);setUploadFiles([]);rebindUpload.current?.click();}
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
  function queueStyleSave(origin: string, layerId: string) {
    const operation = styleQueue.current.then(async () => {
      const style = draftStyles.current[layerId];
      let snapshot = current.current;
      if (!style || !snapshot || snapshot.id !== origin || requested.current !== origin) return;
      for (let attempt = 0; attempt < 2; attempt++) {
        const layer = snapshot.layers.find(value => value.id === layerId);
        if (layer) {
          let saved: Project;
          try {
            saved = await api('PATCH', '/v1/projects/' + origin + '/layers/' + layerId, {revision:snapshot.revision, style}, undefined, 15_000);
          } catch (error: any) {
            if (attempt || error.status !== 409) throw error;
            snapshot = await api('GET', '/v1/projects/' + origin, undefined, undefined, 15_000);
            continue;
          }
          if (requested.current !== origin) return;
          if (mayApplyProject(saved, requested.current, current.current)) {
            current.current = saved;
            setProject(saved);
          }
          const updated = saved.layers.find(value => value.id === layerId);
          if (updated && layerContentKey(layer) !== layerContentKey(updated)) await refresh(origin,true);
        }
        if (draftStyles.current[layerId] === style) {
          delete draftStyles.current[layerId];
          setStyleDrafts({...draftStyles.current});
        }
        if (!Object.keys(draftStyles.current).length) setStyleSaveError('');
        return;
      }
    });
    styleQueue.current = operation.catch(() => {});
    return operation;
  }
  async function flushStyles(origin: string) {
    Object.values(styleTimers.current).forEach(clearTimeout);
    styleTimers.current = {};
    setFlushingStyles(true);
    try {
      await styleQueue.current;
      for (const layerId of Object.keys(draftStyles.current)) await queueStyleSave(origin, layerId);
      setStyleSaveError('');
    } catch (error: any) {
      setStyleSaveError(error.message || '图层样式保存失败');
      throw error;
    } finally { setFlushingStyles(false); }
  }
  function editStyle(layer: Layer, patch: Partial<Layer['style']>) {
    const origin = current.current?.id;
    if (!origin || switchingProject.current) return;
    const style = {...(draftStyles.current[layer.id] || layer.style), ...patch};
    draftStyles.current[layer.id] = style;
    setStyleDrafts({...draftStyles.current});
    clearTimeout(styleTimers.current[layer.id]);
    styleTimers.current[layer.id] = setTimeout(() => {
      delete styleTimers.current[layer.id];
      void queueStyleSave(origin, layer.id).catch(error => setStyleSaveError(error.message || '图层样式保存失败'));
    }, 350);
  }
  async function remove(layer: Layer) {
    const p = current.current; if (!p) return;
    try { await api('DELETE', '/v1/projects/' + p.id + '/layers/' + layer.id + '?revision=' + p.revision); await refresh(p.id); }
    catch (e) { failure(e); }
  }
  async function reorder(layer: Layer, to: number) {
    const p = current.current; if (!p) return;
    const order = p.layers.map(l => l.id), index = order.indexOf(layer.id); if (index < 0 || to < 0 || to >= order.length || to === index) return;
    order.splice(index,1);order.splice(to,0,layer.id);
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
      setSelected(layerId);layoutValue('leftVisible',true);navigate('map');locate(layerId);setError('');
      setResultNotice('成果已显示、置顶并定位。');
    }catch(e){if(requested.current===id)failure(e);}
  }
  function locate(id: string) { setFit(null); requestAnimationFrame(() => setFit(id)); }
  const active = project?.layers.find(l => l.id === selected), content = contents[selected];
  const attributes=useAttributeEditing({projectId:project?.id,layer:active,enabled:content?.kind==='vector'&&!!connectionStatus?.service?.features?.includes('attribute_editing'),editing:!!features.edit,onApplied:features.acceptAttributes,onStart:features.beginAttributes,onFinished:features.finishAttributes});
  const displayStyle = active ? styleDrafts[active.id] || active.style : undefined;
  const renderProject=useMemo(()=>project?{...project,view:!globeEnabled&&project.view.mode==='3d'?{...project.view,mode:'2d' as const,crs:'EPSG:4326',bearing:0,pitch:0}:project.view,layers:project.layers.map(layer=>styleDrafts[layer.id]?{...layer,style:styleDrafts[layer.id]}:layer)}:null,[project,styleDrafts,globeEnabled]);
  const legend=useMemo(()=>{try{return content?.kind==='vector'&&active?.visible?graduatedModel(content.geojson,displayStyle?.classification):null;}catch{return null;}},[content,active?.visible,displayStyle?.classification]);
  const renderedLayer=renderProject?.layers.find(layer=>layer.id===active?.id);
  const sampleLegend=active&&rasterLegends[active.id];
  const rasterPreviewStyle=content?.preview_raster_style;
  const rasterLegend=content?.kind==='raster'&&renderedLayer?.visible&&rasterPreviewStyle?.mode==='single'&&sampleLegend&&
    sampleLegend.key===mapLayerKey(renderedLayer,content,renderProject?.view.mode==='3d'?'globe-WGS84':renderProject?.view.crs||'EPSG:3857')?sampleLegend.data:null;
  const activeTaskCount=tasks.filter(task=>['queued','running','cancelling'].includes(task.status)).length;
  const taskStates=useRef<{project?:string;values:Map<string,string>}>({values:new Map()});
  const [taskNotice,setTaskNotice]=useState<Task|null>(null);
  useEffect(()=>{
    const previous=taskStates.current;
    taskStates.current={project:project?.id,values:new Map(tasks.map(task=>[task.id,task.status]))};
    if(previous.project!==project?.id){setTaskNotice(null);return;}
    const finished=tasks.find(task=>['succeeded','failed'].includes(task.status)&&['queued','running','cancelling'].includes(previous.values.get(task.id)||''));
    if(finished)setTaskNotice(finished);
  },[project?.id,tasks]);
  useEffect(()=>{
    if(!taskNotice)return;
    const timeout=window.setTimeout(()=>setTaskNotice(null),4000);
    return()=>window.clearTimeout(timeout);
  },[taskNotice]);
  const visibleLayout=fitPanelLayout({...layout,rightVisible:false,tableVisible:table&&Boolean(active)},viewportSize.width,viewportSize.height);
  const compactLayers=viewportSize.width<410;
  const layersVisible=!toolbox&&(compactLayers?layersOverlay:visibleLayout.leftVisible);
  function toggleLayers(){
    setToolbox(false);
    if(compactLayers)setLayersOverlay(!layersVisible);
    else layoutValue('leftVisible',!layersVisible);
  }
  const rightVisible=layout.rightVisible;
  const leftMaximum=Math.max(PANEL_LIMITS.leftWidth.min,Math.min(PANEL_LIMITS.leftWidth.max,viewportSize.width-248));
  const rightMaximum=PANEL_LIMITS.rightWidth.max;
  const [pendingRemoval,setPendingRemoval]=useState<Layer|null>(null);
  useEffect(()=>setPendingRemoval(null),[project?.id]);
  const mapTool=availableTools.find(tool=>tool.id===mapToolId);
  const mapTasks=tasks.filter(task=>['map.thematic','map.raster'].includes(task.request.tool_id));
  const renderTask=mapTasks.find(task=>task.id===renderTaskId);
  const renderArtifact=renderTask?.artifact_id;
  const sources=[
    {id:'postgis',label:'PostGIS 空间数据库',disabled:!enabled('data.postgis')},
    {id:'wms',label:'GeoServer / WMS',disabled:!enabled('map.wms')||!connectionStatus?.service?.features?.includes('wms')},
    {id:'geoserver',label:'GeoServer 发布',disabled:!enabled('publish.geoserver')||!connectionStatus?.service?.features?.includes('geoserver_publishing')},
    {id:'online',label:'在线要素服务',disabled:!enabled('data.online')},
    {id:'stac',label:'STAC 遥感目录',disabled:!enabled('data.stac')||!connectionStatus?.service?.features?.includes('stac_pixels')},
    {id:'gee',label:'Earth Engine 遥感目录',disabled:!enabled('earthengine.cloud')||!connectionStatus?.service?.features?.includes('earthengine')},
    {id:'layers',label:'工程图层与数据'},
  ];
  function selectTaskDetail(kind:string,id:string){
    setDiagnosticTaskId(kind==='diagnostic'?id:null);setAnalysisReport(kind==='report'?id:null);
    setDatabaseTaskId(kind==='database'?id:undefined);setDatabaseOpen(kind==='database');
    setMapPreview(kind==='map'?id:null);
    setPythonTaskId(kind==='python'?id:undefined);setPythonOpen(kind==='python');
  }
  const canSnapshot=!!connectionStatus?.service?.features?.includes('selection_snapshots');
  const canCalculate=content?.kind==='vector'&&!!connectionStatus?.service?.features?.includes('field_calculator');
  const canPackage=enabled('workspace.packages')&&!!connectionStatus?.service?.features?.includes('project_packages');
  return <main className="gs-workbench gs-workspace-shell" ref={shell} data-host={host}>
    <WorkbenchSidebar host={host} workspace={workspace} onNavigate={navigate} projects={projects} project={project} onChoose={id=>void choose(id)} onCreate={create} onStatus={()=>setDiagnosticsOpen(true)}
      hasModelSettings={!!modelSettings} ready={ready} connecting={connecting} activeTasks={activeTaskCount}
      disabled={{modeling:!enabled('workflow.models')?EXTENSION_DISABLED_MESSAGE:undefined,cartography:!enabled('map.cartography')?EXTENSION_DISABLED_MESSAGE:undefined}}/>
    <div className="gs-shell-main">
      <header className="gs-workspace-header">
        {onMap?<><strong className="gs-workspace-title">地图</strong><div className="gs-workspace-actions">
          <button className="gs-primary" onClick={addData} disabled={!project}>＋ 添加数据</button>
          <button onClick={()=>setToolbox(!toolbox)} aria-pressed={toolbox} disabled={!project}>分析工具箱</button>
          <div className="gs-mode-switch" role="group" aria-label="地图选择方式">
            <button aria-pressed={features.mode==='click'||renderProject?.view.mode==='3d'} disabled={!project||!!features.edit||drawingOpen} onClick={()=>features.setMode('click')}>点选</button>
            <button aria-pressed={features.mode==='box'} disabled={!project||renderProject?.view.mode==='3d'||!!features.edit||drawingOpen} onClick={()=>features.setMode('box')}>框选</button>
          </div>
          <WorkbenchMenu label="选择与编辑"><FeatureCommands state={features} project={project} activeLayerId={selected} onTable={()=>setTable(true)} canSnapshot={canSnapshot} canCalculate={canCalculate} showMapModes={false}/></WorkbenchMenu>
          <button onClick={()=>setDrawingOpen(true)} disabled={!project||!!features.edit||!enabled('workspace.drawing')}>绘制</button>
          <WorkbenchMenu label="地图设置">
            <label>底图 <select aria-label="选择底图" value={project?.view.basemap||'blank'} disabled={!project} onChange={e=>void changeBasemap(e.target.value as 'osm'|'blank')}><option value="osm">OpenStreetMap</option><option value="blank">空白底图</option></select></label>
            <label>视图 <select aria-label="地图视图" value={renderProject?.view.mode||'2d'} disabled={!project||modeChanging} onChange={e=>void changeMode(e.target.value as '2d'|'3d')}><option value="2d">二维地图</option><option value="3d" disabled={!globeEnabled}>三维地球</option></select></label>
            <button onClick={()=>setCrsOpen(true)} disabled={!project||renderProject?.view.mode==='3d'} aria-label="地图显示坐标系">{renderProject?.view.crs||'EPSG:3857'}</button>
            <button onClick={()=>void exportCurrentMap()} disabled={!project||exporting}>{exporting?'正在导出…':'导出当前视图 PNG'}</button>
            <button disabled={!active||!content||content.kind==='wms'} onClick={()=>active&&void download('/v1/projects/'+project!.id+'/layers/'+active.id+'/content',active.name+'.json').catch(failure)}>导出当前图层</button>
            <button onClick={()=>setQgisOpen(true)} disabled={!project||!enabled('qgis.processing')}>QGIS 工具库</button>
            <button onClick={()=>{setPythonTaskId(undefined);setPythonOpen(true);}} disabled={!project||!enabled('python.gis')}>Python GIS</button>
          </WorkbenchMenu>
          <button aria-label="切换图层栏" aria-pressed={layersVisible} onClick={toggleLayers}>图层</button>
          <button aria-pressed={visibleLayout.tableVisible} disabled={!active||!content||content.kind==='wms'} onClick={()=>setTable(!table)}>属性表</button>
        </div></>:<strong className="gs-workspace-title">{workspaceTitle(workspace)}</strong>}
        <button className="gs-assistant-toggle" aria-label="切换GIS助手栏" aria-pressed={rightVisible} onClick={toggleAssistant}>GIS 助手</button>
      </header>
      {error&&<div className="gs-banner" role="alert"><span>{error}</span><button aria-label="关闭错误提示" onClick={()=>setError('')}>×</button></div>}
      {project&&<BrowserTaskQueue key={'BrowserTaskQueue:'+project.id} project={project} tasks={tasks} authorizedRuns={authorizedBrowserRuns} onChanged={()=>void refresh(project.id)}/>}
      <div className="gs-shell-body">
      <div className="gs-viewport" ref={viewport}>
        <section className="gs-workspace-page gs-map-workspace" aria-label="地图工作区" hidden={!onMap}>
          <div className="gs-body">
          <>{layersVisible&&<><aside className={'gs-layers'+(compactLayers?' gs-layers-overlay':'')} style={{width:visibleLayout.leftWidth}}><div className="gs-panel-header"><h2>图层</h2><button className="gs-panel-close" aria-label="隐藏图层栏" onClick={toggleLayers}>×</button></div>{!project?.layers.length && <p className="gs-empty">添加矢量或栅格数据，选择工具开始分析。</p>}{project&&<LayerList key={project.id} layers={project.layers} contents={contents} selected={selected} onSelect={setSelected}
            canRebind={!!connectionStatus?.service?.features?.includes("layer_resource_rebind")}
            onChange={(layer,patch)=>void patchLayer(layer,patch)} onMove={(layer,index)=>void reorder(layer,index)}
            onLocate={locate} onTable={()=>setTable(true)} onStyle={()=>{setStyleOpen(true);if(compactLayers)setLayersOverlay(false);}} onRebind={startRebind}
            onExport={layer=>void download("/v1/projects/"+project.id+"/layers/"+layer.id+"/content",layer.name+".json").catch(failure)}
            onRemove={setPendingRemoval} sourceStatus={layer=><><small>{unavailable[layer.id]?(unavailable[layer.id].status==='disconnected'?'WMS已断开':unavailable[layer.id].status==='version_mismatch'?'源数据已改变':unavailable[layer.id].status==='missing'?'缺少源数据':'源数据加载失败'):(layer.resource.kind==='wms'?'WMS 在线地图':contents[layer.id]?.kind === 'raster' ? '栅格' : '矢量')}{contents[layer.id]?.descriptor?.feature_count !== undefined ? ' · ' + contents[layer.id].descriptor.feature_count + ' 要素' : ''}</small>{unavailable[layer.id]&&<p className="gs-source-warning" role="status">{layer.resource.kind==='wms'?(unavailable[layer.id].reason||'WMS服务已断开，请管理连接并重新连接。'):'此图层暂不可用，请选择文件重新绑定。'}<button onClick={()=>startRebind(layer)} disabled={!connectionStatus?.service?.features?.includes('layer_resource_rebind')}>{layer.resource.kind==='wms'?'管理WMS连接':'选择源文件…'}</button>{layer.style.classification&&<button onClick={()=>void patchLayer(layer,{style:{...layer.style,classification:null}})}>恢复单色样式</button>}</p>}</>}/>}<div className="gs-layer-footer"><button onClick={addData} disabled={!project}>＋ 添加数据</button></div></aside>{!compactLayers&&<PanelResize axis="horizontal" label="调整图层栏宽度" value={visibleLayout.leftWidth} min={PANEL_LIMITS.leftWidth.min} max={leftMaximum} defaultValue={DEFAULT_PANEL_LAYOUT.leftWidth} onChange={value=>layoutValue('leftWidth',value)}/>}</>}</>
          {toolbox&&project&&<Dock className="gs-docked-toolbox"><ToolboxWindow tools={availableTools} search={search} onSearch={setSearch} onClose={()=>setToolbox(false)} onRun={tool=>{if(tool.id.startsWith('python.'))setPythonOpen(true);else if(tool.id==='qgis.run')setQgisOpen(true);else if(tool.id.startsWith('db.')){setDatabaseTaskId(undefined);setDatabaseMode(tool.id==='db.query'?'query':'tables');openData('postgis');}else {const key=catalogKey(tool);setWindows(values=>values.includes(key)?values:[...values,key]);}}}/></Dock>}
          <section className="gs-center">{project ? <MapPane onRasterLegend={reportRasterLegend} visible={onMap} onCoordinates={reportCoordinates} selectionFit={selectionFit} selection={features.selection} onSelectFeatures={features.select} onMapContext={features.openContext} selectionMode={features.mode} activeLayerId={selected} featureEdit={!!features.edit} editedFeatures={features.changes} onGeometryEdit={features.geometry} project={renderProject!} contents={contents} fit={fit} onView={saveView} onIdentify={value=>{setIdentify(value?.__gsFeatureSelection?null:value);if(value?.__gsFeatureSelection)features.setPanel(true);else features.setPanel(false);}} onError={setError} onRegisterExport={registerMapExport} scaleTarget={scaleTarget} draft={drawingDraft} onDrawPoint={drawingOpen && enabled('workspace.drawing') ? receiveDrawingPoint : undefined} /> : <div className="gs-start"><span>GEOSPACE / GIS</span><h1>从一个地图工程开始</h1><p>把数据、分析过程和成果保存在同一个工程中。</p><ol className="gs-start-steps"><li><strong>创建工程</strong><span>为这次地理分析起个名字</span></li><li><strong>添加数据</strong><span>导入矢量、栅格文件，或连接在线服务</span></li><li><strong>分析与查看成果</strong><span>选择工具或向助手描述目标，在“任务与成果”查看结果</span></li></ol><button className="gs-primary" onClick={create} disabled={!ready}>{connecting?'正在连接 GIS 服务…':'新建工程'}</button>{!ready&&!connecting&&<button onClick={()=>setDiagnosticsOpen(true)}>检查服务连接</button>}</div>}
        <FeatureWorkspace canCalculate={content?.kind==="vector"&&!!connectionStatus?.service?.features?.includes("field_calculator")} canSnapshot={!!connectionStatus?.service?.features?.includes('selection_snapshots')} canEdit={!!connectionStatus?.service?.features?.includes('feature_edits')} state={features} project={project} contents={contents} activeLayerId={selected} onTable={()=>setTable(true)}/>
        {project&&!project.layers.length&&!drawingOpen&&<section className="gs-map-onboarding" aria-label="空工程引导"><small>下一步 · 添加空间数据</small><h2>让地图有内容</h2><p>导入 GeoJSON、Shapefile 或 GeoTIFF。添加后即可定位、调整样式和开始分析。</p><div><button className="gs-primary" onClick={addData}>选择本地文件</button>{enabled('data.online')&&<button onClick={()=>openData('online')}>连接在线数据</button>}</div><small>Shapefile 可多选配套文件，或直接选择 ZIP。</small></section>}
        {identify?.__gsProperties&&!features.panel&&<FeatureInfo value={identify} onClose={()=>setIdentify(null)}/>}
        {features.edit&&!features.panel&&<div className="gs-edit-capsule"><span>几何编辑 · {Object.keys(features.changes).length} 处未保存</span><button onClick={()=>features.setPanel(true)}>编辑面板</button><button disabled={features.busy||!Object.keys(features.changes).length} onClick={features.save}>保存</button><button disabled={features.busy||!features.history.length} onClick={features.undo}>撤销</button><button disabled={features.busy} onClick={features.cancel}>取消</button></div>}
      </section>
          {styleOpen&&active&&<aside className="gs-layer-style-panel" aria-label="图层样式">
            <header className="gs-panel-header"><h2>图层样式</h2><button className="gs-panel-close" aria-label="隐藏图层样式" onClick={()=>setStyleOpen(false)}>×</button></header>
            <div className="gs-style">
              <h3>{active.name}</h3>
              {(flushingStyles||styleDrafts[active.id]||styleSaveError)&&<div className="gs-style-save-status">
                <small role={styleSaveError?'alert':'status'}>{flushingStyles?'正在保存图层样式…':styleSaveError?'图层样式未保存 · '+styleSaveError:'正在保存图层样式…'}</small>
                {styleSaveError&&project&&<button disabled={flushingStyles} onClick={()=>void flushStyles(project.id).then(()=>setError('')).catch(()=>{})}>重试保存样式</button>}
              </div>}
              <fieldset disabled={flushingStyles} className="gs-style-fields">
              {!content?<p className="gs-muted">源数据不可用，请重新绑定后编辑样式。</p>
                :content.kind==='raster'?<RasterStyleEditor key={active.id+':'+active.resource.version} descriptor={content.descriptor} value={displayStyle?.raster} opacity={displayStyle!.opacity} onChange={patch=>editStyle(active,patch)}/>
                :content.kind==='wms'?<WmsStyleEditor descriptor={content.descriptor} value={displayStyle} onChange={patch=>editStyle(active,patch)}/>
                :<VectorStyleEditor geometryTypes={content.descriptor?.geometry_types} geojson={content.geojson} value={displayStyle} onChange={patch=>editStyle(active,patch)}/>}
              </fieldset>
            </div>
          </aside>}
          </div>
          {visibleLayout.tableVisible && active && content && content.kind!=='wms' && <AttributeTable resourceKey={JSON.stringify(active.resource)} onAttributeEdit={content.kind==='vector'&&connectionStatus?.service?.features?.includes('attribute_editing')?attributes.apply:undefined} editHistory={attributes.history} attributeBusy={attributes.busy} attributeError={attributes.error} onCalculate={connectionStatus?.service?.features?.includes("field_calculator")?()=>features.openCalculation(active.id):undefined} onExport={()=>features.openSelectionAction("export")} onAnalyze={()=>features.openSelectionAction("analyze")} canSnapshot={!!connectionStatus?.service?.features?.includes("selection_snapshots")} selectedIndices={features.selection.filter((h:any)=>h.layerId===active.id).map((h:any)=>h.index)} onSelectionChange={(indices:number[])=>features.selectLayer(active.id,indices)} selectionDisabled={!!features.edit} onZoomSelection={index=>{if(index!==undefined)features.selectLayer(active.id,[index]);setSelectionFit(value=>value+1);}} onQuery={features.openQuery} onLocation={features.openLocation} key={active.id} name={active.name} geojson={content?.geojson} kind={content?.kind||'vector'} onClose={()=>setTable(false)} height={visibleLayout.tableHeight} maxHeight={Math.min(640,viewportSize.height-120)} onHeightChange={value=>layoutValue('tableHeight',value)}/>}
          {project&&<details className="gs-map-legend" hidden={!legend&&!rasterLegend} aria-label="地图图例">
            <summary>{active?.name} · 图例</summary>
            <div className="gs-map-legend-content">
              {legend?<VectorLegend model={legend} compact/>:rasterLegend&&<RasterLegend data={rasterLegend} descriptor={content.descriptor} band={rasterPreviewStyle!.band}/>}
            </div>
          </details>}
          <footer className="gs-status gs-map-status">
            <span>{active?.name||'未选择图层'} · {features.edit?'几何编辑':drawingOpen?'绘制':features.mode==='box'?'框选':'点选'}</span>
            <span>已选 {features.selection.length}</span>
            <button className="gs-task-status" disabled={!features.selection.length} onClick={()=>setSelectionFit(value=>value+1)}>缩放至选中</button>
            <button className="gs-task-status" disabled={!features.selection.length||!!features.edit} onClick={()=>features.select([])}>清除</button>
            <span className="gs-coordinate-readout" ref={coordinateTarget} aria-label="鼠标坐标"/>
            <span className="gs-map-scale" ref={setScaleTarget} aria-label="地图比例尺"/>
            <button className="gs-task-status" disabled={!project||renderProject?.view.mode==='3d'} onClick={()=>setCrsOpen(true)}>{renderProject?.view.mode==='3d'?'EPSG:4326':renderProject?.view.crs||'EPSG:3857'}</button>
          </footer>
        </section>
        <section className="gs-workspace-page" aria-label="空间数据库工作区" hidden={workspace!=='data'}>
          {visited.has('data')&&(project?<DataHubWorkspace sources={sources} current={dataSource} onSource={setDataSource}>
            {dataSource==='postgis' && enabled('data.postgis') && project && <DatabaseDialog key={project.id+databaseMode} initialMode={databaseMode} project={project} tasks={tasks} onClose={()=>setDataSource('layers')} onAccepted={()=>refresh(project.id)}/>}
            {dataSource==='online'&&enabled('data.online')&&project&&<OnlineSourcesDialog key={'OnlineSourcesDialog:'+project.id} projectId={project.id} onClose={()=>setDataSource('layers')} onImported={async receipt=>{if(requested.current!==receipt.project_id)return;await refresh(receipt.project_id);if(requested.current===receipt.project_id){setSelected(receipt.layer_id);setResultNotice('已导入当前工程。可切回地图查看。');locate(receipt.layer_id);}}}/>}
            {dataSource==='wms'&&enabled('map.wms')&&project&&<WmsDialog key={'WmsDialog:'+project.id} projectId={project.id} onClose={()=>setDataSource('layers')} onConnectionChanged={()=>refresh(project.id)} onImported={async receipt=>{if(requested.current!==receipt.project_id)return;await refresh(receipt.project_id);if(requested.current===receipt.project_id){setSelected(receipt.layer_id);setResultNotice('已导入当前工程。可切回地图查看。');if(!project.layers.length)locate(receipt.layer_id);}}}/>}
            {dataSource==='geoserver'&&enabled('publish.geoserver')&&project&&<GeoServerDialog key={'GeoServerDialog:'+project.id} projectId={project.id} onClose={()=>setDataSource('layers')} onConnectionChanged={()=>refresh(project.id)} onImported={async receipt=>{if(requested.current!==receipt.project_id)return;await refresh(receipt.project_id);if(requested.current===receipt.project_id){setSelected(receipt.layer_id);setResultNotice('已导入当前工程。可切回地图查看。');locate(receipt.layer_id);}}}/>}
            {dataSource==='stac'&&enabled('data.stac')&&project&&<StacDialog key={'StacDialog:'+project.id} projectId={project.id} onClose={()=>setDataSource('layers')} onImported={async receipt=>{if(requested.current!==receipt.project_id)return;await refresh(receipt.project_id);if(requested.current===receipt.project_id){setSelected(receipt.layer_id);setResultNotice('已导入当前工程。可切回地图查看。');locate(receipt.layer_id);}}}/>}
            {dataSource==='gee'&&!sources.find(source=>source.id==='gee')?.disabled&&project&&<EarthEngineWorkspace key={project.id} projectId={project.id} onAccepted={()=>void refresh(project.id)}/>}
            {dataSource==='layers'&&<div className="gs-workspace-scroll"><h2>工程图层与数据</h2>{project.layers.map(layer=><article className="gs-source-row" key={layer.id}><strong>{layer.name}</strong><small>{contents[layer.id]?.descriptor?.source_crs||layer.resource.kind} · {contents[layer.id]?.descriptor?.feature_count??'—'} 要素</small><button onClick={()=>{navigate('map');setSelected(layer.id);locate(layer.id);}}>在地图查看</button><button disabled={!connectionStatus?.service?.features?.includes('layer_resource_rebind')} onClick={()=>startRebind(layer)}>重新绑定</button></article>)}</div>}
            {sources.find(source=>source.id===dataSource)?.disabled&&<WorkspaceMessage title="该数据源当前不可用"/>}
          </DataHubWorkspace>:<WorkspaceMessage title="先选择一个工程"/>)}
        </section>
        <section className="gs-workspace-page" aria-label="地理建模工作区" hidden={workspace!=='modeling'}><Dock>{visited.has('modeling')&&enabled('workflow.models')&&project&&<ModelBuilder key={'ModelBuilder:'+project.id} project={project} contents={contents} onAuthorizeBrowserRun={(id:string)=>setAuthorizedBrowserRuns(old=>new Set([...old,id]))} embedded onToggleAssistant={toggleAssistant} assistantOpen={rightVisible} onClose={()=>navigate('map')} onAccepted={()=>void refresh(project.id)} onShowResult={showResult}/>}{(!project||!enabled('workflow.models'))&&<WorkspaceMessage title={project?EXTENSION_DISABLED_MESSAGE:'先选择一个工程'}/>}</Dock></section>
        <section aria-label="遥感影像工作区" className="gs-workspace-page" hidden={workspace!=='imagery'}>
          {visited.has('imagery') && (project ? <ImageryWorkspace key={project.id} entries={catalogTools.filter(entry=>entry.catalog?.boxId==='imagery')}
            project={project} contents={contents} selected={selected} onImport={()=>upload.current?.click()}
            onAccepted={()=>void refresh(project.id)} onViewTask={viewSubmittedTask}/> : <WorkspaceMessage title="先选择一个工程"/>)}
        </section>
        <section aria-label="专题图制作工作区" className="gs-workspace-page" hidden={workspace!=='cartography'}>
      {visited.has('cartography')&&project&&<div className="gs-split-workspace gs-cartography-workspace">
        <div className="gs-cartography-controls">
          <div className="gs-source-navigation gs-horizontal"><button aria-pressed={mapToolId==='map.thematic'} onClick={()=>setMapToolId('map.thematic')}>矢量专题图</button><button aria-pressed={mapToolId==='map.raster'} onClick={()=>setMapToolId('map.raster')}>栅格专题图</button></div>
          <Dock>{mapTool?<CartographyDialog key={project.id+':'+mapTool.id} tool={mapTool} project={project} contents={contents} offset={0} initialLayerId={selected} onClose={()=>navigate('map')} onViewTask={viewSubmittedTask} onAccepted={task=>{setRenderTaskId(task.id);void refresh(project.id);}}/>:<WorkspaceMessage title="没有可用的制图工具"/>}</Dock>
        </div>
        <div className="gs-cartography-result">
          <Dock>{renderArtifact?<MapPreview artifactId={renderArtifact} onClose={()=>{setRenderTaskId(null);setMapPreview(null);}}/>:<WorkspaceMessage title={renderTaskId?'正在生成专题图':'专题图预览'}>{renderTask?.error&&<p role="alert">{renderTask.error}</p>}</WorkspaceMessage>}</Dock>
          {mapTasks.length>0&&<div className="gs-cartography-history" role="group" aria-label="历史成图">{mapTasks.map(task=><button key={task.id} aria-pressed={task.id===renderTaskId} onClick={()=>setRenderTaskId(task.id)}><strong>{task.request.output_name||'专题图'}</strong><small>{task.status==='succeeded'?'已生成':task.status==='failed'?'失败':'等待成图'}</small></button>)}</div>}
        </div>
      </div>}
    </section>
        <section className="gs-workspace-page" aria-label="任务与成果工作区" hidden={workspace!=='tasks'}>
          {visited.has('tasks')&&<div className="gs-split-workspace gs-tasks-workspace">
            <div className="gs-tasks-content">{project?<TaskPanel key={'TaskPanel:'+project.id} tasks={tasks} tools={tools} contents={contents} notice={resultNotice} focusTask={taskFocus} pythonEnabled={enabled('python.gis')} onResult={id=>void showResult(id)} onDiagnostics={id=>selectTaskDetail('diagnostic',id)} onReport={id=>selectTaskDetail('report',id)} onPython={id=>selectTaskDetail('python',id)} onTable={id=>selectTaskDetail('database',id)} onMap={id=>selectTaskDetail('map',id)} onDownload={task=>void download('/v1/artifacts/'+task.artifact_id,(task.request.output_name||'GIS成果')+'.json').catch(failure)} onCancel={async id=>{const origin=project.id;await api('POST','/v1/projects/'+origin+'/tasks/'+id+'/cancel');if(requested.current===origin)await refresh(origin);}}/>:<p className="gs-empty">新建或选择工程后，在这里查看任务与成果。</p>}</div>
            <Dock>{analysisReport&&<AnalysisReportDialog artifactId={analysisReport} task={tasks.find(task=>task.artifact_id===analysisReport)} onClose={()=>setAnalysisReport(null)}/>}{diagnosticTaskId&&project&&<TaskDiagnostics projectId={project.id} taskId={diagnosticTaskId} onClose={()=>setDiagnosticTaskId(null)}/>}
              {databaseOpen&&databaseTaskId&&<DatabaseArtifactWindow error={databaseResultError} artifact={databaseArtifact} onClose={()=>setDatabaseOpen(false)}/>}
              {mapPreview&&<MapPreview artifactId={mapPreview} onClose={()=>setMapPreview(null)}/>}
              {pythonTaskId&&pythonOpen&&project&&enabled('python.gis')&&<PythonGisDialog key={'python:'+project.id} project={project} contents={contents} tasks={tasks} initialTaskId={pythonTaskId} onClose={()=>setPythonOpen(false)} onChanged={()=>refresh(project.id)}/>}
              {!analysisReport&&!diagnosticTaskId&&!databaseOpen&&!mapPreview&&!pythonTaskId&&<WorkspaceMessage title="选择任务以查看成果或诊断"/>}
            </Dock>
          </div>}
        </section>
        <section className="gs-workspace-page gs-workspace-scroll" aria-label="插件与引擎工作区" hidden={workspace!=='extensions'}>
          {visited.has('extensions')&&<>{extensionsPanel?.(updateExtensions)}<h2>计算引擎与运行环境</h2><Dock><ServiceDiagnostics status={connectionStatus} connecting={connecting} onCheck={()=>setConnectionRetry(value=>value+1)} onClose={()=>navigate('map')}/></Dock></>}
        </section>
        {modelSettings&&<section className="gs-workspace-page gs-workspace-scroll" aria-label="模型配置工作区" hidden={workspace!=='model-config'}>{visited.has('model-config')&&modelSettings}</section>}
        <section className="gs-workspace-page gs-workspace-scroll" aria-label="工程与设置工作区" hidden={workspace!=='settings'}>
          <h2>工程管理</h2><p>{project?.name||'尚未选择工程'}</p>
          <div className="gs-settings-actions"><button className="gs-primary" onClick={create} disabled={!ready}>新建工程</button><button onClick={()=>setPackageMode('import')} disabled={!ready||!canPackage}>打开工程包…</button><button onClick={()=>setPackageMode('export')} disabled={!project||!canPackage}>保存工程包…</button></div>
          <h2>界面与地图</h2><div className="gs-settings-actions"><button onClick={()=>setCrsOpen(true)} disabled={!project||renderProject?.view.mode==='3d'}>二维地图坐标系</button><button onClick={()=>setLayout({...DEFAULT_PANEL_LAYOUT})}>恢复默认布局</button><button onClick={()=>setDiagnosticsOpen(true)}>GIS 服务检查</button></div>
        </section>
      </div>
      {rightVisible&&<button className="gs-assistant-scrim" tabIndex={-1} onClick={closeAssistant} aria-label="关闭助手抽屉"/>}
      {rightVisible&&<PanelResize axis="horizontal" direction={-1} label="调整助手栏宽度" value={layout.rightWidth} min={PANEL_LIMITS.rightWidth.min} max={rightMaximum} defaultValue={DEFAULT_PANEL_LAYOUT.rightWidth} onChange={value=>layoutValue('rightWidth',value)}/>}
      <aside className="gs-right gs-right-conversation gs-assistant-drawer" aria-label="GIS 助手" style={{width:layout.rightWidth}} hidden={!rightVisible}>
        <header className="gs-panel-header"><h2>GIS 助手</h2><button className="gs-panel-close" aria-label="隐藏GIS助手栏" onClick={closeAssistant}>×</button></header>
        <div className="gs-assistant-content">{enabled('assistant.gis')?renderAssistant(project,{agentDraft}):<p className="gs-muted">{EXTENSION_DISABLED_MESSAGE}</p>}</div>
      </aside>
      {taskNotice&&<div className="gs-task-toast" role="status">
        <span>{taskNotice.request.output_name||'GIS 分析'}{taskNotice.status==='succeeded'?'已完成':'失败'}</span>
        {taskNotice.output_layer_id?<button onClick={()=>{void showResult(taskNotice.output_layer_id!);setTaskNotice(null);}}>在地图定位</button>
          :<button onClick={()=>{navigate('tasks');if(taskNotice.status==='failed')selectTaskDetail('diagnostic',taskNotice.id);setTaskNotice(null);}}>查看任务</button>}
        <button aria-label="关闭任务提示" onClick={()=>setTaskNotice(null)}>×</button>
      </div>}
      </div>
    </div>
    {pendingRemoval&&<ModelConfirmation title="移除图层" message={'移除图层「'+pendingRemoval.name+'」？源数据仍会保留。'} onConfirm={()=>{void remove(pendingRemoval);setPendingRemoval(null);}} onCancel={()=>setPendingRemoval(null)}/>}
    <input ref={upload} type="file" multiple accept=".shp,.shx,.dbf,.prj,.cpg,.qpj,.qix,.sbn,.sbx,.geojson,.json,.gpkg,.kml,.gml,.gpx,.fgb,.csv,.zip,.tif,.tiff,.img,.jp2,.dem,.asc" hidden onChange={e => { setUploadFiles(Array.from(e.target.files||[])); e.target.value = ''; }} />
    <input ref={rebindUpload} aria-label="选择重新绑定的源文件" type="file" multiple accept=".shp,.shx,.dbf,.prj,.cpg,.geojson,.json,.gpkg,.kml,.gml,.gpx,.fgb,.csv,.zip,.tif,.tiff,.img,.jp2,.dem,.asc" hidden onChange={e=>{setUploadFiles(Array.from(e.target.files||[]));e.target.value='';}}/>
  <div className="gs-window-layer" aria-label="工作台浮动窗口">
    {onMap&&project&&features.calculationAction&&<FieldCalculator key={features.calculationAction.id} action={features.calculationAction} project={project} contents={contents} editing={!!features.edit} onClose={()=>features.setCalculationAction(null)} onApplied={features.acceptAttributes} onStart={features.beginAttributes} onFinished={features.finishAttributes}/>}
    {onMap&&project&&features.selectionAction&&<SelectionActionsPanel key={'selection:'+project.id+':'+features.selectionAction.id} action={features.selectionAction} project={project} contents={contents} tools={availableTools} editing={!!features.edit} onViewTask={viewSubmittedTask} onClose={()=>features.setSelectionAction(null)} onAccepted={async(receipt:any,show:boolean)=>{const id=project.id;await refresh(id);if(requested.current===id&&show){setSelected(receipt.layer_id);setTable(true);}}}/>}
    {onMap&&project&&features.locationOpen&&<LocationSelectionPanel key={'location:'+project.id} project={project} contents={contents} activeLayerId={selected} selection={features.selection} editing={!!features.edit} onApply={features.selectLayer} onClose={()=>features.setLocationOpen(false)} onTable={layerId=>{setSelected(layerId);setTable(true);}}/>}
    {onMap&&project&&features.queryOpen&&<AttributeSelectionPanel key={project.id} project={project} contents={contents} activeLayerId={selected} selection={features.selection} editing={!!features.edit} onApply={features.selectLayer} onClose={()=>features.setQueryOpen(false)} onTable={layerId=>{setSelected(layerId);setTable(true);}}/>}
    {onMap && project && windows.map((id,index)=>{const tool=resolveCatalogTool(catalogTools,id,availableTools);return tool?<ToolDialog key={id} offset={index} onViewTask={viewSubmittedTask} initialLayerId={selected} defaultImplementation={preferred[tool.id]} tool={tool} project={project} contents={contents} onClose={()=>setWindows(v=>v.filter(k=>k!==id))} onAccepted={()=>void refresh(project.id)}/>:null;})}
    {onMap && drawingOpen && enabled('workspace.drawing') && project && <DrawingPanel projectId={project.id} onClose={() => { setDrawingOpen(false); setDrawingDraft(null); drawingHandler.current=null; }} onRegisterHandler={registerDrawing} onPreview={setDrawingDraft} onSaved={async receipt => { await refresh(receipt.project_id); if (requested.current === receipt.project_id) { setSelected(receipt.layer_id); locate(receipt.layer_id); } }} />}
    {uploadFiles.length > 0 && project && <FileImportDialog key={project.id + uploadFiles.map(file=>file.name).join(',')} files={uploadFiles} rebindName={rebindTarget?.name} onClose={() => {setUploadFiles([]);setRebindTarget(null);}} onImported={rebindTarget?rebindImported:addImported} />}
    {onMap && qgisOpen && enabled('qgis.processing') && <QgisCatalog onRun={setQgisAlgorithm} onClose={() => setQgisOpen(false)} onBuffer={() => { setPreferred(v => ({ ...v, 'vector.buffer': 'qgis' })); setWindows(v => v.includes('vector.buffer') ? v : [...v, 'vector.buffer']); setQgisOpen(false); }} />}
    {diagnosticsOpen&&<ServiceDiagnostics status={connectionStatus} connecting={connecting} onCheck={()=>setConnectionRetry(value=>value+1)} onClose={()=>setDiagnosticsOpen(false)}/>}
  {onMap&&!pythonTaskId&&pythonOpen&&project&&enabled('python.gis')&&<PythonGisDialog key={'python:'+project.id} project={project} contents={contents} tasks={tasks} initialTaskId={pythonTaskId} onClose={()=>setPythonOpen(false)} onChanged={()=>refresh(project.id)}/>}
  {packageMode&&enabled('workspace.packages')&&<ProjectPackageDialog mode={packageMode} project={project} onClose={()=>setPackageMode(null)} onBeforeExport={prepareProjectPackage} onImported={async receipt=>{setProjects(old=>[receipt.project,...old.filter(value=>value.id!==receipt.project.id)]);await choose(receipt.project.id);if(current.current?.id!==receipt.project.id)throw new Error('工程已导入，请从工程列表重新打开');}}/>}
  {createOpen&&<ProjectDialog onCreate={createProject} onClose={()=>setCreateOpen(false)}/>}
  {crsOpen&&project&&<CrsDialog key={'CrsDialog:'+project.id} current={project.view.crs||'EPSG:3857'} onApply={changeCrs} onClose={()=>setCrsOpen(false)}/>}
  {onMap && qgisAlgorithm && enabled('qgis.processing') && project && <QgisRunDialog algorithmId={qgisAlgorithm} project={project} contents={contents} initialLayerId={selected} onClose={()=>setQgisAlgorithm(null)} onAccepted={()=>refresh(project.id)} />}</div></main>;
}
