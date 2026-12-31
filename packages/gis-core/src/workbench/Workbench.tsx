import {ProjectLibrary} from './ProjectLibrary';
import {CrsName} from './crsNames';
import {PublicationStudio} from './PublicationStudio';
import {MapHistory,useMapHistory} from './MapHistory';
import {AgentFrame,type Channel} from './AgentFrame';
import {AssistantStudio} from './AssistantStudio';
import {hasReport,normalizedCard,readTaskLink,validId} from './assistantPresentation.mjs';
import {activeTerrain,demElevationStats,terrainLayers} from './globeTerrain.mjs';
import {FigureStudio} from './FigureStudio';
import type {Table} from './figureSpec.ts';
import {AnalysisReportDialog} from './AnalysisReportDialog';
import {useFloatingWindow} from './useFloatingWindow';
import {catalogKey,createToolCatalog,resolveCatalogTool} from './toolCatalog.mjs';
import {TaskPanel} from './TaskPanel';
import {rasterDisplayDefaults} from './rasterStyle.mjs';
import {LayerList} from './LayerList';
import {LayerExportDialog} from './LayerExportDialog';
import {layerContentKey} from './layerResources.mjs';
import {TaskDiagnostics} from './TaskDiagnostics';
import {revealResult,sameCamera} from './resultPresentation.mjs';
import {PythonGisDialog} from './PythonGisDialog';
import {BrowserTaskQueue} from './BrowserTaskQueue';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Content, Layer, Project, Task, Tool } from './api';
import { api, download, toolName } from './api';
import {MapGrid,LayoutMenu} from './MapGrid';
import {useMapWorkspace} from './useMapWorkspace';
import {MapLinkPort} from './MapLinkPort';
import {visibleLayers,paneContent,counts as paneCounts} from './mapWorkspace.mjs';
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
import { folderGroups, groupImports } from './shapefile';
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
import {runTutorial,tutorialResultLayer} from './tutorials.mjs';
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
export function Workbench({renderAssistant, host='dsh', extensionsPanel, modelSettings, headerActions, theme}:{
  renderAssistant:(project:Project|null,context?:{agentDraft?:AssistantDraft;channel?:Channel})=>React.ReactNode;
  host?:'web'|'dsh'; extensionsPanel?:(onChanged:()=>void)=>React.ReactNode; modelSettings?:React.ReactNode; headerActions?:React.ReactNode|((project:Project|null,mapLink:MapLinkPort|null)=>React.ReactNode); theme?:'dark'|'light';
}) {
  const [agent,setAgent]=useState(()=>host==='web'&&new URLSearchParams(window.location.search).get('view')==='agent');
  const [split,setSplit]=useState(false);
  function agentMode(open:boolean){
    setAgent(open);setSplit(false);
    const url=new URL(window.location.href);
    if(open)url.searchParams.set('view','agent');else url.searchParams.delete('view');
    window.history.replaceState(window.history.state,'',url);
  }
  const [workspace,setWorkspace]=useState<WorkspaceId>(()=>workspaceFromSearch(window.location.search,!!modelSettings));
  const [visited,setVisited]=useState(()=>new Set<WorkspaceId>([workspace]));
  const [dataSource,setDataSource]=useState('layers');
  const [studio,setStudio]=useState<boolean|'plate'>(new URLSearchParams(window.location.search).get('panel')==='plate'?'plate':false);
  const [incoming,receive]=useState<any>();
  useEffect(()=>{
    function open(e:Event){
      const record=(e as CustomEvent).detail;
      if(record?.project_id!==current.current?.id)return;
      receive({...record,stamp:Date.now()});agentMode(false);navigate('cartography');setStudio('plate')
    }
    window.addEventListener('geospace-plate',open);
    return ()=>window.removeEventListener('geospace-plate',open)
  },[]);
  const [studioSource,setStudioSource]=useState<{table:Table;title:string;id:string;project:string}>();
  const [mapToolId,setMapToolId]=useState('map.thematic');
  const [showMobileHint,setShowMobileHint]=useState(() => {
    if(host!=='web' || new URLSearchParams(window.location.search).get('view')==='desktop')return false;
    try { return sessionStorage.getItem('gs-keep-desktop')!=='1'; } catch { return true; }
  });
  const [replay,setReplay]=useState<Task|null>(null);
  const [otsuSource,setOtsuSource]=useState<Layer|null>(null);
  const [renderTaskId,setRenderTaskId]=useState<string|null>(null);
  const [mapRevision,setMapRevision]=useState<{task:Task;nonce:number}|null>(null);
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
      if(next!=='tasks'&&url.searchParams.has('task')){for(const key of ['task','project','result'])url.searchParams.delete(key);if(current.current?.id)url.searchParams.set('project_id',current.current.id);}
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
  const {project,setProject,contents,tasks,hasMore,moreTasks,selected,setSelected,fit,setFit,unavailable,current,cache,versions,requested,refresh,beginProject,invalidate}=useProjectWorkspace(failure);
  const panes=useMapWorkspace(project,current,setProject,failure);
  const [queuePaused,setQueuePaused]=useState(false);
  const [importQueue,setImportQueue]=useState<File[][]>([]);
  const batchChoice=useRef<Record<string,boolean>>({});
  const [library,setLibrary]=useState<{files:File[];layers:string[]}|null>(null);
  function showLibrary(files:File[]=[],layers:string[]=[]){setLibrary({files,layers});}
  useEffect(()=>setLibrary(null),[project?.id]);
  function queueImports(files:File[]){
    if(files.some(f=>/\.xlsx?$/i.test(f.name))){showLibrary(files);return;}
    if(!files.length)return;
    if(uploadFiles.length&&!rebindTarget){
      setImportQueue(old=>[...old,...groupImports(files)]);setQueuePaused(false);return;
    }
    batchChoice.current={};setQueuePaused(false);
    const [first,...remaining]=groupImports(files);
    setImportQueue(remaining);
    setUploadFiles(first||[]);
  }
  const [allLayers,setAllLayers]=useState(false),[focusIds,setFocusIds]=useState<string[]>();
  const activeView=panes.active?.view||project?.view;
  const paneLayers:Layer[]=project&&panes.active?visibleLayers(project,panes.active):project?.layers||[];

  function activatePane(id:string){
    if(panes.active?.id===id||paneLocked)return;
    const pane=panes.workspace?.panes.find(q=>q.id===id);
    if(!pane)return;
    setFit(null);setFocusIds(undefined);setIdentify(null);setAllLayers(false);
    setSelected(pane.layers.some(l=>l.layer_id===selected)?selected:pane.layers[0]?.layer_id||'');
    panes.update(v=>({...v,active_pane_id:id}));
  }
  const {layout,setLayout,viewportSize,viewport,table,setTable,layoutValue}=useWorkbenchLayout();
  const {windows,setWindows,search,setSearch,toolbox,setToolbox,identify,setIdentify,packageMode,setPackageMode,crsOpen,setCrsOpen,databaseOpen,setDatabaseOpen,databaseTaskId,setDatabaseTaskId,qgisAlgorithm,setQgisAlgorithm,mapPreview,setMapPreview,drawingOpen,setDrawingOpen,drawingDraft,setDrawingDraft,onlineOpen,setOnlineOpen,stacOpen,setStacOpen,wmsOpen,setWmsOpen,geoserverOpen,setGeoserverOpen,uploadFiles,setUploadFiles,rebindTarget,setRebindTarget,modelBuilderOpen,setModelBuilderOpen,authorizedBrowserRuns,setAuthorizedBrowserRuns,pythonOpen,setPythonOpen,pythonTaskId,setPythonTaskId,qgisOpen,setQgisOpen,preferred,setPreferred,resetWindows,diagnosticTaskId,setDiagnosticTaskId,databaseMode,setDatabaseMode,analysisReport,setAnalysisReport}=useWorkbenchWindows();
  const [createOpen,setCreateOpen]=useState(false),[connectionRetry,setConnectionRetry]=useState(0),[connecting,setConnecting]=useState(true);
  const [diagnosticsOpen,setDiagnosticsOpen]=useState(false),[connectionStatus,setConnectionStatus]=useState<any>(null);
  const [resultNotice,setResultNotice]=useState('');
  const [taskFocus,setTaskFocus]=useState<{id:string}>();
  const [linkedTask,setLinkedTask]=useState<{projectId:string;taskId:string;action:string}|null>(null);
  const openSerial=useRef(0);
  function viewSubmittedTask(id: string) {
    setTaskFocus({id});
    navigate('tasks');
    if (project) void refresh(project.id);
  }
  const [agentDraft,setAgentDraft]=useState<AssistantDraft>();
  // Drafts from a map selection are delivered once, never replayed into a new thread.
  useEffect(()=>{if(host==='web'&&agentDraft)setAgentDraft(undefined)},[host,agentDraft]);
  const features=useFeatureWorkspace({project,contents,activeLayerId:selected,onActive:setSelected,onRefresh:refresh,onStartEdit:()=>{setDrawingOpen(false);setDrawingDraft(null);drawingHandler.current=null;},onAgent:(draft:any)=>{setAgentDraft(draft);openAssistant();}});
  const [error, setError] = useState(''), [ready, setReady] = useState(false);
  const [styleOpen, setStyleOpen] = useState(false);
  const [floatingTools, setFloatingTools] = useState<string[]>([]);
  const [activeDockedTool, setActiveDockedTool] = useState<string | null>(null);
  useEffect(()=>{setFloatingTools([]);setActiveDockedTool(null);setStyleFileNotice('');},[project?.id]);
  function openTool(id:string){
    setWindows(values=>values.includes(id)?values:[...values,id]);
    setFloatingTools(values=>values.filter(item=>item!==id));
    setActiveDockedTool(id);
    setStyleOpen(false);
  }
  function closeTool(id:string){
    setWindows(values=>values.filter(item=>item!==id));
    setFloatingTools(values=>values.filter(item=>item!==id));
  }
  function toggleToolFloat(id:string){
    setFloatingTools(values=>{
      if(values.includes(id)){setActiveDockedTool(id);setStyleOpen(false);return values.filter(item=>item!==id);}
      return [...values,id];
    });
  }
  function openAssistant(){layoutValue('rightVisible',true);}
  function closeAssistant(){layoutValue('rightVisible',false);}
  function toggleAssistant(){if(agent){agentMode(false);return}layoutValue('rightVisible',!layout.rightVisible);}
  useEffect(()=>{
    const shortcut=(event:KeyboardEvent)=>{
      if(!shell.current?.contains(document.activeElement)||event.defaultPrevented)return;
      if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='j'){event.preventDefault();toggleAssistant();}
      if(event.key==='Escape'&&!(event.target instanceof HTMLElement&&event.target.closest('dialog,[role=dialog],details[open]'))){
        if(agent){if(split)setSplit(false);else agentMode(false);return;}
        if(layout.rightVisible){closeAssistant();return;}
        if(onMap&&styleOpen){setStyleOpen(false);return;}
        if(onMap&&features.panel&&!features.busy){features.setPanel(false);return;}
        if(onMap&&features.mode==='box')features.setMode('click');
      }
    };
    document.addEventListener('keydown',shortcut);
    return()=>document.removeEventListener('keydown',shortcut);
  },[agent,split,layout.rightVisible,styleOpen,onMap,features.mode,features.panel,features.busy]);
  useEffect(()=>{
    setQueuePaused(false);setImportQueue([]);setUploadFiles([]);setRebindTarget(null);
  },[project?.id]);
  function addData(){if(queuePaused){setQueuePaused(false);return;}setRebindTarget(null);upload.current?.click();}
  const shapeFolder=useRef<HTMLInputElement>(null);
  function addShapeFolder(){setRebindTarget(null);shapeFolder.current?.click();}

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
  const styleFileInput=useRef<HTMLInputElement>(null);
  const [styleFileNotice,setStyleFileNotice]=useState('');
  useEffect(()=>{
    if(panes.workspace){clearTimeout(viewTimer.current??undefined);latestView.current=null;}
  },[panes.workspace?.layout]);
  const MapSurface=panes.workspace?MapGrid:MapPane;
  const paneLocked=!!features.edit||drawingOpen;
  const historyTools=useMapHistory({project,current,refresh,failure,blocked:paneLocked||modeChanging,
    flush:async()=>{
      if(!project)return;
      await flushStyles(project.id);
      await panes.flush();
      if(viewTimer.current&&latestView.current?.projectId===project.id&&!panes.workspace){
        clearTimeout(viewTimer.current);viewTimer.current=null;
        const {projectId,...camera}=latestView.current;
        const p=current.current;
        if(p?.id===projectId){
          const saved=await api('PATCH','/v1/projects/'+p.id,{revision:p.revision,view:{...p.view,...camera}});
          if(mayApplyProject(saved,requested.current,current.current)){current.current=saved;setProject(saved);}
        }
      }
    },
    reset:()=>{clearTimeout(viewTimer.current??undefined);latestView.current=null;setFit(null);setFocusIds(undefined);setIdentify(null);panes.resetCamera();}
  });
  if(project&&(!current.current||current.current.id!==project.id||current.current.revision<=project.revision))current.current=project;
  function failure(e:any){setError(e?.message||'GIS 服务暂时不可用');}
  async function choose(id: string) {
    if (switchingProject.current) return;
    switchingProject.current = true;
    const origin = current.current?.id;
    try {
      if(origin)try{await panes.flush();}catch(e){failure(e);return;}
      setFocusIds(undefined);setAllLayers(false);
      if (origin && Object.keys(draftStyles.current).length) {
        try { await flushStyles(origin); }
        catch { setError('图层样式尚未保存，已留在当前工程。请在样式面板重试，或重新选择目标工程。'); return; }
      }
      openSerial.current++;setLinkedTask(null);setResultNotice('');setTaskFocus(undefined);setAgentDraft(undefined);setStyleOpen(false);setRasterLegends({});setRenderTaskId(null);setMapRevision(null);setSelectionFit(0);resetWindows();setOtsuSource(null);setReplay(null);features.cancel();drawingHandler.current=null;
      clearTimeout(viewTimer.current);
      setStyleSaveError('');exportEpoch.current++;setExporting(false);latestView.current=null;
      setTutorialRun(null);setTutorialFeedback(null);
      beginProject(id);setError('');
      if(origin&&id!==origin&&host==='web'){
        const u=new URL(window.location.href);for(const k of ['project','task','result'])u.searchParams.delete(k);
        if(id)u.searchParams.set('project_id',id);else u.searchParams.delete('project_id');
        window.history.replaceState(window.history.state,'',u);
      }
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
        const link=readTaskLink(window.location.search);
        if(link){
          if(link.error||!p.projects.some((entry:Project)=>entry.id===link.projectId)){
            setError(link.error||'链接所指的工程不可用，未打开其他工程。');return;
          }
          await choose(link.projectId!);
          if(active&&requested.current===link.projectId)setLinkedTask({projectId:link.projectId!,taskId:link.taskId!,action:link.action!});
          return;
        }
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
  const [tutorialRun,setTutorialRun]=useState<{projectId:string;kind:string;receipt:any;initialLayer?:string}|null>(null);
  const [tutorialFeedback,setTutorialFeedback]=useState<{projectId:string;text:string;layerId?:string}|null>(null);
  const tutorialView=useRef({workspace,selected});
  tutorialView.current={workspace,selected};
  useEffect(()=>{
    if(!tutorialRun || project?.id!==tutorialRun.projectId)return;
    const {projectId,kind,initialLayer}=tutorialRun,abort=new AbortController();
    const active=()=>!abort.signal.aborted && requested.current===projectId;
    (async()=>{
      let receipt=tutorialRun.receipt;
      // An accepted pipeline may still be publishing. Follow only this run, even
      // if unrelated tasks finish, and stop on unmount/project switch or a deadline.
      for(let attempt=0;active() && ['running','cancelling'].includes(receipt.status) && attempt<12;attempt++){
        if(!receipt.pipeline_id)break;
        receipt=await api('GET','/v1/projects/'+projectId+'/pipelines/'+receipt.pipeline_id+'?wait_seconds=4',undefined,abort.signal,12_000);
      }
      if(!active())return;
      if(receipt.status!=='succeeded'){
        const text=['failed','cancelled'].includes(receipt.status)
          ? '示例分析'+(receipt.status==='failed'?'失败':'已取消')+'。'+(receipt.error||'请到任务与成果核对。')
          : '示例已提交，尚未确认最终成果。可在任务与成果查看最新状态。';
        setTutorialFeedback({projectId,text});return;
      }
      await refresh(projectId,true);
      if(!active())return;
      const layer=tutorialResultLayer(kind,receipt,current.current?.layers||[]);
      if(!layer){setTutorialFeedback({projectId,text:'示例分析已完成，但最终成果图层未在当前工程找到。请到任务与成果检查。'});return;}
      const focus=tutorialView.current;
      if(focus.workspace==='map' && (!focus.selected || focus.selected===initialLayer || focus.selected===layer.id)){
        setSelected(layer.id);setFit(layer.id);
      }
      setTutorialFeedback({projectId,text:'示例分析已完成：'+layer.name+'。',layerId:layer.id});
    })().catch(e=>{if(active())setTutorialFeedback({projectId,text:'示例已提交，未能核对最终状态：'+(e?.message||'请查看任务与成果。')});})
      .finally(()=>{if(active())setTutorialRun(null);});
    return ()=>abort.abort();
  },[tutorialRun,project?.id,refresh]);
  function create(){setCreateOpen(true);}
  async function createProject(name:string,tutorial?:string) {
    const p:Project=await api('POST','/v1/projects',{name});
    setProjects(old=>[p,...old.filter(value=>value.id!==p.id)]);
    let receipt:any,message='';
    if(tutorial){
      try { receipt=await runTutorial(tutorial,p.id,api); }
      catch(e:any){message='示例工程已创建，分析未确认完成。'+e.message;}
    }
    await choose(p.id);
    if(tutorial && current.current?.id===p.id){
      navigate('map');
      if(message)setError(message);
      else if(receipt){
        setTutorialFeedback({projectId:p.id,text:'正在核对示例的最终成果…'});
        setTutorialRun({projectId:p.id,kind:tutorial,receipt,initialLayer:current.current.layers[0]?.id});
      }
    }
    if(current.current?.id!==p.id)throw new Error('工程已创建，但载入失败，请重试选择此工程');
  }
  async function prepareProjectPackage() {
    const origin=current.current?.id;if(!origin)throw new Error('请先选择工程');
    clearTimeout(viewTimer.current);
    await flushStyles(origin);
    await panes.flush();if(panes.workspace)return;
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
    const area=definition.area,center=panes.active?.view.center||view.center;
    if(area&&(center[1]<area[1]||center[1]>area[3]||(area[0]<=area[2]?(center[0]<area[0]||center[0]>area[2]):(center[0]<area[0]&&center[0]>area[2]))))throw new Error('当前地图中心不在 '+crs+' 的适用区域，请先定位到该区域的数据，再切换坐标系');
    if(panes.active){panes.patch(q=>({...q,view:{...q.view,crs}}));return;}
    const saved=await api('PATCH','/v1/projects/'+p.id,{revision:p.revision,view:{...view,crs}});
    if(mayApplyProject(saved,requested.current,current.current)){current.current=saved;setProject(saved);setError('');}
  }
  async function addImported(result: any) {
    const p = current.current; if (!p) return;
    await panes.flush();
    const saved = await api('POST', '/v1/projects/' + p.id + '/layers', { name: result.descriptor.name, resource: result.resource, ...(result.display?{style:{raster:result.display}}:{}) });
    await refresh(p.id);
    if (requested.current === p.id) {
      setSelected(saved.layers.at(-1).id);
      if(!panes.active)setFit(saved.layers.at(-1).id);
      else if(!panes.active.layers.length)panes.patch(q=>({...q,fit_mode:'auto'}));
    }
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
    if(panes.active&&patch.visible!==undefined){
      panes.visibility({[layer.id]:patch.visible});return;
    }
    const p = current.current; if (!p) return;
    try {
      const saved = await api('PATCH', '/v1/projects/' + p.id + '/layers/' + layer.id, { revision: p.revision, ...patch });
      if (mayApplyProject(saved, requested.current, current.current)) { current.current = saved; setProject(saved); }
      await refresh(p.id);
      setError('');
    } catch (e: any) {
      if (e?.status === 409) {
        try {
          const latest: Project = await api('GET', '/v1/projects/' + p.id);
          const saved = await api('PATCH', '/v1/projects/' + p.id + '/layers/' + layer.id, { revision: latest.revision, ...patch });
          if (mayApplyProject(saved, requested.current, current.current)) { current.current = saved; setProject(saved); }
          await refresh(p.id);
          setError('');
          return;
        } catch (retryErr) {
          failure(retryErr);
          await refresh(p.id);
          return;
        }
      }
      failure(e);
      await refresh(p.id);
    }
  }
  async function batchVisibility(visibility: Record<string, boolean>) {
    if(panes.active){panes.visibility(visibility);return;}
    const p = current.current; if (!p) return;
    try {
      const saved = await api('PATCH', '/v1/projects/' + p.id, { revision: p.revision, layer_visibility: visibility });
      if (mayApplyProject(saved, requested.current, current.current)) { current.current = saved; setProject(saved); }
      await refresh(p.id);
      setError('');
    } catch (e: any) {
      if (e?.status === 409) {
        try {
          const latest: Project = await api('GET', '/v1/projects/' + p.id);
          const saved = await api('PATCH', '/v1/projects/' + p.id, { revision: latest.revision, layer_visibility: visibility });
          if (mayApplyProject(saved, requested.current, current.current)) { current.current = saved; setProject(saved); }
          await refresh(p.id);
          setError('');
          return;
        } catch (retryErr) {
          failure(retryErr);
          await refresh(p.id);
          return;
        }
      }
      failure(e);
      await refresh(p.id);
    }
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
            const latest = await api('GET', '/v1/projects/' + origin, undefined, undefined, 15_000);
            if(JSON.stringify(latest.layers.find((v:Layer)=>v.id===layerId)?.style)!==JSON.stringify(layer.style))throw error;
            snapshot=latest;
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
  async function importStyleFile(file: File) {
    const p=current.current,layer=p?.layers.find(l=>l.id===selected);
    if(!p||!layer)return;
    if(!/[.](qml|lyrx)$/i.test(file.name)){setStyleFileNotice('请选择 .qml 或 .lyrx 样式文件');return;}
    if(file.size>2*1024*1024){setStyleFileNotice('样式文件不能超过 2 MiB');return;}
    setFlushingStyles(true);setStyleFileNotice('');setStyleSaveError('');
    try{
      await flushStyles(p.id);
      const rev=current.current?.revision??p.revision;
      const contentText=await file.text();
      const res=await api('POST','/v1/projects/'+p.id+'/layers/'+layer.id+'/style-file/import',{revision:rev,filename:file.name,content:contentText});
      delete draftStyles.current[layer.id];
      setStyleDrafts({...draftStyles.current});
      await refresh(p.id);
      setStyleFileNotice(res.warnings?.length?'已导入样式：'+res.warnings.join(' '):'已导入并应用样式文件。');
    }catch(e:any){
      setStyleFileNotice(e?.message||'样式文件导入失败');
    }finally{
      setFlushingStyles(false);
    }
  }
  async function exportStyleFile(format:'qml'|'lyrx') {
    const p=current.current,layer=p?.layers.find(l=>l.id===selected);
    if(!p||!layer)return;
    setFlushingStyles(true);setStyleFileNotice('');
    try{
      await flushStyles(p.id);
      const res=await api('POST','/v1/projects/'+p.id+'/layers/'+layer.id+'/style-file/export',{format});
      const blob=new Blob([res.content],{type:res.media_type||'application/octet-stream'});
      const url=URL.createObjectURL(blob),link=document.createElement('a');
      link.href=url;link.download=res.filename||(layer.name+'.'+format);link.click();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
      setStyleFileNotice('已导出样式文件 '+(res.filename||('.'+format)));
    }catch(e:any){
      setStyleFileNotice(e?.message||'样式文件导出失败');
    }finally{
      setFlushingStyles(false);
    }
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
    if(historyTools.state?.flags[layer.id]?.locked){setError('请先解除图层锁定');return;}
    if(panes.active){
      panes.patch(q=>({...q,layers:q.layers.map(row=>row.layer_id===layer.id?
        {...row,style_override:{...(row.style_override||layer.style),...patch}}:row)}));return;
    }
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
    if(panes.active){
      panes.patch(q=>{const list=q.layers.slice(),i=list.findIndex(row=>row.layer_id===layer.id);
        if(i>=0)list.splice(to,0,...list.splice(i,1));return {...q,layers:list};});return;
    }
    const order = p.layers.map(l => l.id), index = order.indexOf(layer.id); if (index < 0 || to < 0 || to >= order.length || to === index) return;
    order.splice(index,1);order.splice(to,0,layer.id);
    try { await api('PATCH', '/v1/projects/' + p.id, { revision: p.revision, layer_order: order }); await refresh(p.id); }
    catch (e) { failure(e); }
  }
  function saveView(center: [number, number], zoom: number, camera?:{bearing:number;pitch:number}) {
    if(switchingView.current||(!globeEnabled&&current.current?.view.mode==='3d'))return;
    const origin = current.current?.id;
    if(sameCamera(current.current?.view,center,zoom,camera)){
      clearTimeout(viewTimer.current);viewTimer.current=null;latestView.current=null;return;
    }
    const previousView=current.current?.view;
    panes.rememberView({center,zoom,...camera});
    latestView.current={projectId:origin,center,zoom,...camera};
    clearTimeout(viewTimer.current);
    viewTimer.current = setTimeout(async () => {
      viewTimer.current=null;
      const p = current.current; if (!p || p.id !== origin || requested.current !== origin) return;
      if(sameCamera(p.view,center,zoom,camera)||JSON.stringify(p.view)!==JSON.stringify(previousView))return;
      try { const saved = await api('PATCH', '/v1/projects/' + p.id, { revision: p.revision, view: { ...p.view, center, zoom, ...camera } }); if (mayApplyProject(saved,requested.current,current.current)) { current.current = saved; setProject(saved); } }
      catch (e) { await refresh(p.id); }
    }, 500);
  }
  async function changeMapSettings(settings: {basemap?: 'osm'|'blank'|'satellite';terrain_source?: string; vertical_exaggeration?: number; elevation_base?: number; elevation_clamp_base?: boolean}) {
    const p=current.current;
    if(panes.active){panes.patch(q=>({...q,view:{...q.view,...settings}}));return;}
    if(!p||switchingView.current)return;
    switchingView.current=true;setModeChanging(true);clearTimeout(viewTimer.current);
    const {projectId:_,...camera}=latestView.current?.projectId===p.id?latestView.current:{};
    try{
      const saved=await api('PATCH','/v1/projects/'+p.id,{revision:p.revision,view:{...p.view,...camera,...settings}});
      if(mayApplyProject(saved,requested.current,current.current)){current.current=saved;panes.rememberView(saved.view);setProject(saved);}
    }catch(e){if(requested.current===p.id){failure(e);await refresh(p.id);}}
    finally{switchingView.current=false;setModeChanging(false);}
  }
  async function changeMode(mode:'2d'|'3d') {
    if(mode==='3d'&&!globeEnabled)return;
    if(panes.active){panes.patch(q=>({...q,view:{...q.view,mode,pitch:mode==='3d'?q.view.pitch||50:0}}));return;}
    const p=current.current;if(!p||switchingView.current||p.view.mode===mode)return;
    switchingView.current=true;setModeChanging(true);clearTimeout(viewTimer.current);setFit(null);setIdentify(null);exportEpoch.current++;setExporting(false);
    const {projectId:_,...camera}=latestView.current?.projectId===p.id?latestView.current:{};const view={...p.view,...camera,mode};
    try{
      let notice='';
      if(mode==='3d'&&!view.pitch)view.pitch=50;
      if(mode==='2d'){
        const definition=await api('GET','/v1/crs/'+view.crs),area=definition.area,center=view.center;
        if(area&&(center[1]<area[1]||center[1]>area[3]||(area[0]<=area[2]?(center[0]<area[0]||center[0]>area[2]):(center[0]<area[0]&&center[0]>area[2])))){
          notice='当前位置超出所选坐标系的适用区域，已使用 WGS84 二维地图。可以定位数据后重新选择投影。';view.crs='EPSG:4326';
        }
      }
      if(requested.current!==p.id)return;
      const saved=await api('PATCH','/v1/projects/'+p.id,{revision:current.current?.revision??p.revision,view});
      if(mayApplyProject(saved,requested.current,current.current)){current.current=saved;panes.rememberView(saved.view);setProject(saved);latestView.current={projectId:p.id,center:saved.view.center,zoom:saved.view.zoom,bearing:saved.view.bearing,pitch:saved.view.pitch};setError(notice);}
    }catch(e){if(requested.current===p.id){failure(e);await refresh(p.id);}}finally{switchingView.current=false;setModeChanging(false);}
  }
  async function exportCurrentMap() {
    const p=current.current,handler=mapExport.current;if(!p||!handler||exporting)return;
    const token=++exportEpoch.current;setExporting(true);setError('');
    try{const blob=await handler();if(token!==exportEpoch.current||requested.current!==p.id)return;const url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download=mapFilename(p.name);link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){if(token===exportEpoch.current&&requested.current===p.id)failure(e);}finally{if(token===exportEpoch.current)setExporting(false);}
  }
  const replayTool=replay && availableTools.find(t=>t.id===replay.request.tool_id);
  function replayTask(task:Task){
    if(!availableTools.some(tool=>tool.id===task.request.tool_id)){
      setError('原工具未启用，请检查扩展设置。');
      return;
    }
    setReplay(task);setOtsuSource(null);navigate('map');
  }
  const reportTask=analysisReport ? tasks.find(task=>task.artifact_id===analysisReport) : undefined;
  const reportSource=reportTask?.request.input.source as {kind?:string;id?:string}|undefined;
  const canResearch=enabled('workspace.packages') && Boolean(reportTask?.tool_version && reportSource?.kind==='artifact' &&
    tasks.some(task=>task.artifact_id===reportSource.id && task.request.tool_id==='raster.index' &&
      task.request.input.index==='MNDWI' && task.tool_version && task.source_snapshot &&
      project?.layers.some(layer=>layer.resource.id===task.source_snapshot?.id && layer.resource.version===task.source_snapshot?.version)));
  const otsuTool=availableTools.find(tool=>tool.id==='raster.otsu');
  function analyzeIndex(task:Task){
    const layer=project?.layers.find(item=>item.id===task.output_layer_id);
    if(!layer || layer.resource.kind!=='artifact' || layer.resource.id!==task.artifact_id){
      setError('原始 MNDWI 成果图层已移除或重新绑定，请重新生成指数。');
      return;
    }
    setReplay(null);setOtsuSource(layer); navigate('map');
  }
  async function showResult(layerId:string,expected?:{id:string;version:string}){
    const id=current.current?.id;if(!id)return;
    setResultNotice('');
    try{
      const result=await revealResult(api,id,layerId,()=>requested.current===id,expected);
      if(result.empty){setResultNotice('查询已完成，结果为 0 个要素；没有可显示的几何。请检查筛选条件、研究范围与源坐标系。');return;}
      await refresh(id);if(requested.current!==id)return;
      setSelected(layerId);layoutValue('leftVisible',true);navigate('map');locate(layerId);setError('');
      setResultNotice(result.transparent?'已定位。图层透明度为零，可在样式中调整。':'已显示并定位，保留原顺序与样式。');
    }catch(e){if(requested.current===id)failure(e);}
  }
  function locate(id: string) {
    if(panes.active){setFocusIds([id]);panes.patch(q=>({...q,fit_mode:'manual'}));return;}
    setFit(null); requestAnimationFrame(() => setFit(id)); }
  const emptyProject=useRef<string|null>(null);
  useEffect(()=>{
    if(!project){emptyProject.current=null;return;}
    if(!project.layers.length){emptyProject.current=project.id;return;}
    if(emptyProject.current!==project.id)return;
    const target=project.layers.find(layer=>{
      const c=contents[layer.id];
      return layer.visible && (c?.bounds||c?.descriptor?.bbox);
    });
    if(target){emptyProject.current=null;setFit(target.id);}
  },[project?.id,project?.layers,contents]);
  const active = paneLayers.find(l=>l.id===selected)||(allLayers?project?.layers.find(l=>l.id===selected):undefined), content = panes.active&&project?paneContent(project,panes.active.id,selected,contents[selected]):contents[selected];
  const attributes=useAttributeEditing({projectId:project?.id,layer:active,enabled:content?.kind==='vector'&&!!connectionStatus?.service?.features?.includes('attribute_editing'),editing:!!features.edit,onApplied:features.acceptAttributes,onStart:features.beginAttributes,onFinished:features.finishAttributes});
  const displayStyle = active ? styleDrafts[active.id] || active.style : undefined;
  const layers=panes.active?paneLayers:project?.layers;
  const renderedLayers=useMemo(()=>layers?.map(layer=>styleDrafts[layer.id]?{...layer,style:styleDrafts[layer.id]}:layer)??[],[layers,styleDrafts]);
  const renderProject=useMemo(()=>project?{...project,view:!globeEnabled&&activeView?.mode==='3d'?{...activeView,mode:'2d' as const,crs:'EPSG:4326',bearing:0,pitch:0}:activeView!,layers:renderedLayers}:null,[project,renderedLayers,globeEnabled,activeView]);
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
  // Must match the bottom-sheet container query; a 256px inline toolbox leaves
  // only 216px of map in a 480px workbench.
  const compactLayers=viewportSize.width<=560;
  const mobileProjectId=project?.id || requested.current || (!ready && new URLSearchParams(window.location.search).get('project_id'));
  const mobileHref='/?view=mobile'+(mobileProjectId?'&project_id='+encodeURIComponent(mobileProjectId):'');
  const layersVisible=!toolbox&&(compactLayers?layersOverlay:visibleLayout.leftVisible);
  function toggleLayers(){
    setToolbox(false);
    if(compactLayers)setLayersOverlay(!layersVisible);
    else layoutValue('leftVisible',!layersVisible);
  }
  const rightVisible=agent||layout.rightVisible;
  const leftMaximum=Math.max(PANEL_LIMITS.leftWidth.min,Math.min(PANEL_LIMITS.leftWidth.max,viewportSize.width-248));
  const rightMaximum=PANEL_LIMITS.rightWidth.max;
  const [exportLayer,setExportLayer]=useState<Layer|null>(null);
  useEffect(()=>setExportLayer(null),[project?.id]);
  const [pendingRemoval,setPendingRemoval]=useState<Layer|null>(null);
  useEffect(()=>setPendingRemoval(null),[project?.id]);
  const mapTool=availableTools.find(tool=>tool.id===mapToolId);
  const mapTasks=tasks.filter(task=>['map.thematic','map.raster'].includes(task.request.tool_id));
  const renderTask=mapTasks.find(task=>task.id===renderTaskId);
  const renderArtifact=renderTask?.artifact_id;
  const stopped=renderTask?.status==='failed'||renderTask?.status==='cancelled';
  const sources=[
    {id:'layers',label:'工程图层与数据'},
    {id:'postgis',label:'PostGIS 空间数据库',disabled:!enabled('data.postgis')},
    {id:'wms',label:'GeoServer / WMS',disabled:!enabled('map.wms')||!connectionStatus?.service?.features?.includes('wms')},
    {id:'geoserver',label:'GeoServer 发布',disabled:!enabled('publish.geoserver')||!connectionStatus?.service?.features?.includes('geoserver_publishing')},
    {id:'online',label:'在线要素服务',disabled:!enabled('data.online')},
    {id:'stac',label:'STAC 遥感目录',disabled:!enabled('data.stac')||!connectionStatus?.service?.features?.includes('stac_pixels')},
    {id:'gee',label:'Earth Engine 遥感目录',disabled:!enabled('earthengine.cloud')||!connectionStatus?.service?.features?.includes('earthengine')},
  ];
  function selectTaskDetail(kind:string,id:string){
    setDiagnosticTaskId(kind==='diagnostic'?id:null);setAnalysisReport(kind==='report'?id:null);
    setDatabaseTaskId(kind==='database'?id:undefined);setDatabaseOpen(kind==='database');
    setMapPreview(kind==='map'?id:null);
    setPythonTaskId(kind==='python'?id:undefined);setPythonOpen(kind==='python');
  }
  async function openAssistantTarget(projectId:string,taskId:string,action:string){
    if(!validId(taskId)||!validId(projectId)||requested.current!==projectId||current.current?.id!==projectId)return;
    const serial=++openSerial.current, stillCurrent=()=>requested.current===projectId&&openSerial.current===serial;
    try{
      const task=await api('GET','/v1/projects/'+projectId+'/tasks/'+taskId);
      if(!stillCurrent())return;
      if(task?.project_id!==projectId||task.id!==taskId)throw new Error('此任务不属于当前工程。');
      let card=null;
      if(['layer','map','report'].includes(action)){
        const descriptor=await api('GET','/v1/projects/'+projectId+'/assistant-results/'+taskId);
        if(!stillCurrent())return;
        if(descriptor.project_id===projectId&&descriptor.result?.task_id===taskId)card=normalizedCard(descriptor.result,projectId);
      }
      if(!stillCurrent())return;
      await refresh(projectId,true);
      if(!stillCurrent())return;
      // Resolve the action against the current service record, never an ID or URL from prose.
      const exact=card&&task.status==='succeeded'&&card.artifactId&&task.artifact_id===card.artifactId;
      if(action==='layer'&&exact&&card!.layerId===task.output_layer_id&&current.current?.layers.some(l=>l.id===card!.layerId&&l.resource.kind==='artifact'&&l.resource.id===card!.artifactId&&l.resource.version===card!.resourceVersion)){
        if((shell.current?.clientWidth||window.innerWidth)<780)closeAssistant();
        setTaskFocus({id:taskId});navigate('tasks');await showResult(card!.layerId!,{id:card!.artifactId!,version:card!.resourceVersion!});return;
      }
      setResultNotice('');setTaskFocus({id:taskId});navigate('tasks');
      if((shell.current?.clientWidth||window.innerWidth)<780)closeAssistant();
      if(action==='diagnostic'&&task.status==='failed')selectTaskDetail('diagnostic',taskId);
      else if(exact&&((action==='report'&&hasReport(card))||(action==='map'&&card!.kind==='map')))selectTaskDetail(action,card!.artifactId!);
      else{selectTaskDetail('none','');if(!['task','diagnostic'].includes(action))setResultNotice('该成果已变化或不能在此视图打开，已定位原始任务。');}
    }catch(e:any){
      if(stillCurrent()){selectTaskDetail('none','');setTaskFocus(undefined);navigate('tasks');setResultNotice(e.status===404?'在本工程找不到链接所指的任务或成果。':e.message||'无法打开此成果。');}
    }
  }
  useEffect(()=>{
    if(!linkedTask||project?.id!==linkedTask.projectId)return;
    setLinkedTask(null);void openAssistantTarget(linkedTask.projectId,linkedTask.taskId,linkedTask.action);
  },[linkedTask,project?.id]);
  const canSnapshot=!!connectionStatus?.service?.features?.includes('selection_snapshots');
  const canCalculate=content?.kind==='vector'&&!!connectionStatus?.service?.features?.includes('field_calculator');
  const canPackage=enabled('workspace.packages')&&!!connectionStatus?.service?.features?.includes('project_packages');
  const modelingEmbedded=workspace==='modeling'&&Boolean(project)&&enabled('workflow.models');
  const mapLink=useMemo(()=>host==='web'&&onMap&&project&&activeView?.mode==='2d'&&!paneLocked&&!modeChanging?new MapLinkPort():null,
    [host,onMap,project?.id,panes.active?.id,activeView?.mode,activeView?.basemap,activeView?.crs,paneLocked,modeChanging]);
  const scopedHeaderActions=typeof headerActions==='function'?headerActions(project,mapLink):headerActions;
  const leftDockOpen=Boolean(toolbox&&project)||layersVisible;
  const leftDockWidth=toolbox&&project?Math.max(visibleLayout.leftWidth,256):visibleLayout.leftWidth;
  const openToolEntries=windows.map(id=>({id,tool:resolveCatalogTool(catalogTools,id,availableTools)})).filter((item):item is {id:string;tool:Tool}=>Boolean(item.tool));
  const dockedToolEntries=openToolEntries.filter(item=>!floatingTools.includes(item.id));
  const floatingToolEntries=openToolEntries.filter(item=>floatingTools.includes(item.id));
  const currentDockedToolId=dockedToolEntries.some(item=>item.id===activeDockedTool)?activeDockedTool:dockedToolEntries.at(-1)?.id||null;
  const currentTerrainLayer=renderProject?.view.mode==='3d'?activeTerrain(renderedLayers,contents,activeView?.terrain_source):undefined;
  const terrainStats=currentTerrainLayer?demElevationStats(contents[currentTerrainLayer.id]):null;
  const currentExaggeration=activeView?.vertical_exaggeration??1;
  const currentElevationBase=activeView?.elevation_base??0;
  const clampElevationBase=Boolean(activeView?.elevation_clamp_base);
  return <main className="gs-workbench gs-workspace-shell" ref={shell} data-host={host} data-agent={agent?(split?'split':'full'):undefined}>
    <WorkbenchSidebar host={host} workspace={workspace} onNavigate={navigate} projects={projects} project={project} onChoose={id=>void choose(id)} onCreate={create} onStatus={()=>setDiagnosticsOpen(true)}
      hasModelSettings={!!modelSettings} ready={ready} connecting={connecting} activeTasks={activeTaskCount}
      disabled={{modeling:!enabled('workflow.models')?EXTENSION_DISABLED_MESSAGE:undefined,cartography:!enabled('map.cartography')?EXTENSION_DISABLED_MESSAGE:undefined}}/>
    <div className="gs-shell-main">
      <header className="gs-workspace-header" hidden={modelingEmbedded}>
        {onMap?<><strong className="gs-workspace-title">地图</strong><div className="gs-workspace-actions">
          <button className="gs-primary" onClick={addData} disabled={!project}>{queuePaused?'继续导入（'+(importQueue.length+1)+'）':'＋ 添加数据'}</button>
          <span className="gs-toolbar-sep" aria-hidden="true"/>
          <button onClick={()=>showLibrary()} disabled={!project}>工程资源</button>
          <button onClick={()=>setToolbox(!toolbox)} aria-pressed={toolbox} disabled={!project}>分析工具箱</button>
          <div className="gs-mode-switch" role="group" aria-label="地图选择方式">
            <button aria-pressed={features.mode==='click'||renderProject?.view.mode==='3d'} disabled={!project||!!features.edit||drawingOpen} onClick={()=>features.setMode('click')}>点选</button>
            <button aria-pressed={features.mode==='box'} disabled={!project||renderProject?.view.mode==='3d'||!!features.edit||drawingOpen} onClick={()=>features.setMode('box')}>框选</button>
          </div>
          <WorkbenchMenu label="选择与编辑"><FeatureCommands state={features} project={project} activeLayerId={selected} onTable={()=>setTable(true)} canSnapshot={canSnapshot} canCalculate={canCalculate} showMapModes={false}/></WorkbenchMenu>
          <button onClick={()=>setDrawingOpen(true)} disabled={!project||!!features.edit||!enabled('workspace.drawing')}>绘制</button>
          <span className="gs-toolbar-sep" aria-hidden="true"/>
          {project&&<LayoutMenu manager={panes} locked={paneLocked}/>}
          {globeEnabled&&project&&<button className="gs-dimension" aria-label="切换二维与三维" title="切换二维与三维" disabled={modeChanging||!!features.edit||drawingOpen} aria-pressed={renderProject?.view.mode==='3d'} onClick={()=>void changeMode(renderProject?.view.mode==='3d'?'2d':'3d')}>{renderProject?.view.mode==='3d'?'返回 2D':'进入 3D'}</button>}
          {project&&<MapHistory tools={historyTools}/>}
          <WorkbenchMenu label="地图设置">
            <label>底图 <select aria-label="选择底图" value={activeView?.basemap||'blank'} disabled={!project||modeChanging} onChange={e=>void changeMapSettings({basemap:e.target.value as 'osm'|'blank'|'satellite'})}><option value="blank">空白底图（离线国境线）</option><option value="satellite">卫星影像</option><option value="osm">OpenStreetMap</option></select></label>
            <label>视图 <select aria-label="地图视图" value={renderProject?.view.mode||'2d'} disabled={!project||modeChanging} onChange={e=>void changeMode(e.target.value as '2d'|'3d')}><option value="2d">二维地图</option><option value="3d" disabled={!globeEnabled}>三维地球</option></select></label>
            {renderProject?.view.mode==='3d'&&<label>地形高程 <select aria-label="地形高程" disabled={modeChanging} value={activeView?.terrain_source||'auto'} onChange={e=>void changeMapSettings({terrain_source:e.target.value})}><option value="auto">自动识别 DEM</option><option value="none">平坦地球</option>{terrainLayers(renderedLayers,contents).map((layer:any)=><option key={layer.id} value={layer.id}>{layer.name}</option>)}</select></label>}
            {renderProject?.view.mode==='3d'&&<>
              <div className="gs-elevation-control">
                <label>高程夸张倍率
                  <span className="gs-elevation-inputs">
                    <input type="range" aria-label="高程夸张滑块" min="0" max="10" step="0.1" disabled={modeChanging} value={Math.min(10,currentExaggeration)} onChange={e=>void changeMapSettings({vertical_exaggeration:Number(e.target.value)})}/>
                    <input type="number" aria-label="要素高程倍率" min="0" max="20" step="0.1" disabled={modeChanging} value={currentExaggeration} onChange={e=>{if(e.target.value==='')return;const v=Number(e.target.value);if(Number.isFinite(v)&&v>=0&&v<=20)void changeMapSettings({vertical_exaggeration:v});}}/>
                  </span>
                </label>
                <div className="gs-elevation-presets">
                  {[1,2,3,5,10].map(f=><button key={f} type="button" disabled={modeChanging} aria-pressed={currentExaggeration===f} onClick={()=>void changeMapSettings({vertical_exaggeration:f})}>{f}×</button>)}
                </div>
              </div>
              <div className="gs-elevation-control">
                <label>基准平面 (m)
                  <input type="number" aria-label="基准平面高程" min="-12000" max="12000" step="10" disabled={modeChanging} value={currentElevationBase} onChange={e=>{if(e.target.value==='')return;const v=Number(e.target.value);if(Number.isFinite(v)&&v>=-12000&&v<=12000)void changeMapSettings({elevation_base:v});}}/>
                </label>
                <div className="gs-elevation-presets">
                  <button type="button" disabled={modeChanging} aria-pressed={currentElevationBase===0} onClick={()=>void changeMapSettings({elevation_base:0})}>海平面 0 m</button>
                  {terrainStats?.min!=null&&<button type="button" disabled={modeChanging} onClick={()=>void changeMapSettings({elevation_base:terrainStats.min!})}>DEM 最低 ({terrainStats.min} m)</button>}
                  {terrainStats?.mean!=null&&<button type="button" disabled={modeChanging} onClick={()=>void changeMapSettings({elevation_base:terrainStats.mean!})}>DEM 均值 ({terrainStats.mean} m)</button>}
                </div>
              </div>
              <label className="gs-elevation-check">
                <span>低于基准面压平</span>
                <input type="checkbox" aria-label="裁剪基准面以下高程" disabled={modeChanging} checked={clampElevationBase} onChange={e=>void changeMapSettings({elevation_clamp_base:e.target.checked})}/>
              </label>
            </>}
            <button onClick={()=>setCrsOpen(true)} disabled={!project||renderProject?.view.mode==='3d'} aria-label="地图显示坐标系"><CrsName code={renderProject?.view.crs||'EPSG:3857'}/></button>
            <button onClick={()=>void exportCurrentMap()} disabled={!project||exporting}>{exporting?'正在导出…':'导出当前视图 PNG'}</button>
            <button disabled={!active||!content||content.kind==='wms'} onClick={()=>active&&setExportLayer(active)}>导出当前图层</button>
            <button onClick={()=>setQgisOpen(true)} disabled={!project||!enabled('qgis.processing')}>QGIS 工具库</button>
            <button onClick={()=>{setPythonTaskId(undefined);setPythonOpen(true);}} disabled={!project||!enabled('python.gis')}>Python GIS</button>
          </WorkbenchMenu>
          <button aria-label="切换图层栏" aria-pressed={layersVisible} onClick={toggleLayers}>图层</button>
          <button aria-pressed={visibleLayout.tableVisible} disabled={!active||!content||content.kind==='wms'} onClick={()=>setTable(!table)}>属性表</button>
        </div></>:<strong className="gs-workspace-title">{workspaceTitle(workspace)}</strong>}
        <div className="gs-workspace-header-end">
          {host==='web'&&enabled('assistant.gis')&&<button className="ga-enter" onClick={()=>agentMode(true)}>GeoSpace Agent</button>}
          <button className="gs-assistant-toggle"  aria-label="切换GIS助手栏" aria-pressed={rightVisible} onClick={toggleAssistant}>GIS 助手</button>
          {!modelingEmbedded&&scopedHeaderActions}
        </div>
      </header>
      {tutorialFeedback && tutorialFeedback.projectId===project?.id && <div className="gs-tutorial-status" role="status" aria-label="教学示例状态">
        <span>{tutorialFeedback.text}</span>
        {tutorialFeedback.layerId && <button type="button" onClick={()=>void showResult(tutorialFeedback.layerId!)}>在地图查看成果</button>}
        <button type="button" aria-label="关闭示例提示" onClick={()=>setTutorialFeedback(null)}>×</button>
      </div>}
      {error&&<div className="gs-banner" role="alert"><span>{error}</span><button aria-label="关闭错误提示" onClick={()=>setError('')}>×</button></div>}
      {project&&<BrowserTaskQueue key={'BrowserTaskQueue:'+project.id} project={project} tasks={tasks} authorizedRuns={authorizedBrowserRuns} onChanged={()=>void refresh(project.id)}/>}
      <div className="gs-shell-body">
      <div className="gs-viewport" ref={viewport}>
        <section className="gs-workspace-page gs-map-workspace" aria-label="地图工作区" hidden={!onMap}>
          {showMobileHint && <aside className="gs-mobile-hint" aria-label="窄屏视图选择">
            <a href={mobileHref}>切换到移动版</a>
            <button type="button" onClick={()=>{
              setShowMobileHint(false);
              try { sessionStorage.setItem('gs-keep-desktop','1'); } catch { /* session storage unavailable */ }
            }}>继续使用桌面版</button>
          </aside>}
          <div className="gs-body">
          {leftDockOpen&&<><aside className={'gs-layers gs-left-dock'+(compactLayers?' gs-layers-overlay':'')+(toolbox&&project?' is-toolbox':'')} style={{width:leftDockWidth}}>
            <div className="gs-panel-header gs-left-dock-header">
              <div className="gs-left-tabs" role="tablist" aria-label="左侧面板">
                <button type="button" role="tab" aria-selected={!(toolbox&&project)} onClick={()=>{setToolbox(false);if(compactLayers)setLayersOverlay(true);else layoutValue('leftVisible',true);}}>图层{project?<small>{project.layers.length}</small>:null}</button>
                <button type="button" role="tab" aria-selected={Boolean(toolbox&&project)} disabled={!project} onClick={()=>setToolbox(true)}>工具箱</button>
              </div>
              <button className="gs-panel-close" aria-label={toolbox&&project?'收起分析工具箱':'隐藏图层栏'} onClick={()=>{if(toolbox&&project)setToolbox(false);else toggleLayers();}}>×</button>
            </div>
            {toolbox&&project?<Dock className="gs-docked-toolbox"><ToolboxWindow hideHeader tools={availableTools} search={search} onSearch={setSearch} onClose={()=>setToolbox(false)} onRun={tool=>{if(tool.id.startsWith('python.'))setPythonOpen(true);else if(tool.id==='qgis.run')setQgisOpen(true);else if(tool.id.startsWith('db.')){setDatabaseTaskId(undefined);setDatabaseMode(tool.id==='db.query'?'query':'tables');openData('postgis');}else openTool(catalogKey(tool));}}/></Dock>:<>
              <div className="gs-layers-body">
                {!project?.layers.length && <p className="gs-empty">添加矢量或栅格数据，选择工具开始分析。</p>}
                {project&&<LayerList onManage={ids=>showLibrary([],ids)} historyTools={historyTools} key={project.id+(panes.active?.id||'')} layers={allLayers&&panes.active?project.layers.map(l=>paneLayers.find(v=>v.id===l.id)||{...l,visible:false}):renderedLayers}
                  onPalette={(layer,palette)=>editStyle(layer,{raster:{...(layer.style.raster||rasterDisplayDefaults(contents[layer.id].descriptor)),mode:'single',palette}})}
                  terrainId={currentTerrainLayer?.id} onOpacity={(layer,opacity)=>editStyle(layer,{opacity})}
                  paneTools={{manager:panes,project,all:allLayers,setAll:setAllLayers,focus:ids=>{setFocusIds(ids);panes.patch(q=>({...q,fit_mode:'manual'}));},globe:globeEnabled,refresh,failure}} contents={contents} selected={selected} canRebind={!!connectionStatus?.service?.features?.includes("layer_resource_rebind")} styleOpen={styleOpen} tableOpen={visibleLayout.tableVisible} onSelect={setSelected}
                  onChange={(layer,patch)=>void patchLayer(layer,patch)} onBatchVisibility={visibility=>void batchVisibility(visibility)} onMove={(layer,index)=>void reorder(layer,index)}
                  onLocate={locate} onTable={()=>setTable(true)} onStyle={()=>{setStyleOpen(true);if(compactLayers)setLayersOverlay(false);}} onRebind={startRebind}
                  onExport={layer=>setExportLayer(layer)}
                  onRemove={setPendingRemoval} sourceStatus={layer=><><small>{unavailable[layer.id]?(unavailable[layer.id].status==='disconnected'?'WMS已断开':unavailable[layer.id].status==='version_mismatch'?'源数据已改变':unavailable[layer.id].status==='missing'?'缺少源数据':'源数据加载失败'):(layer.resource.kind==='wms'?'WMS 在线地图':contents[layer.id]?.kind === 'raster' ? '栅格' : '矢量')}{contents[layer.id]?.descriptor?.feature_count !== undefined ? ' · ' + contents[layer.id].descriptor.feature_count + ' 要素' : ''}</small>{unavailable[layer.id]&&<p className="gs-source-warning" role="status">{layer.resource.kind==='wms'?(unavailable[layer.id].reason||'WMS服务已断开，请管理连接并重新连接。'):'此图层暂不可用，请选择文件重新绑定。'}<button onClick={()=>startRebind(layer)} disabled={!connectionStatus?.service?.features?.includes('layer_resource_rebind')}>{layer.resource.kind==='wms'?'管理WMS连接':'选择源文件…'}</button>{layer.style.classification&&<button onClick={()=>void patchLayer(layer,{style:{...layer.style,classification:null}})}>恢复单色样式</button>}</p>}</>}/>}
              </div>
              <div className="gs-layer-footer"><button onClick={addData} disabled={!project}>＋ 导入图层</button></div>
            </>}
          </aside>{!compactLayers&&<PanelResize axis="horizontal" label="调整图层栏宽度" value={visibleLayout.leftWidth} min={PANEL_LIMITS.leftWidth.min} max={leftMaximum} defaultValue={DEFAULT_PANEL_LAYOUT.leftWidth} onChange={value=>layoutValue('leftWidth',value)}/>}</>}
          <div className="gs-map-stage">
            <section className="gs-center" onPointerDownCapture={panes.interact} onWheelCapture={panes.interact} onKeyDownCapture={panes.interact}>{project ? <MapSurface key={historyTools.epoch} flags={historyTools.state?.flags} mapLink={mapLink} manager={panes} globe={globeEnabled} activate={activatePane} locked={paneLocked} focusIds={focusIds} theme={theme} onRasterLegend={reportRasterLegend} visible={onMap} onCoordinates={reportCoordinates} selectionFit={selectionFit} selection={features.selection} onSelectFeatures={features.select} onMapContext={features.openContext} selectionMode={features.mode} activeLayerId={selected} featureEdit={!!features.edit} editedFeatures={features.changes} onGeometryEdit={features.geometry} project={panes.workspace?project:renderProject!} contents={contents} fit={fit} onView={saveView} onIdentify={value=>{setIdentify(value?.__gsFeatureSelection?null:value);if(value?.__gsFeatureSelection)features.setPanel(true);else features.setPanel(false);}} onError={setError} onRegisterExport={registerMapExport} scaleTarget={scaleTarget} draft={drawingDraft} onDrawPoint={drawingOpen && enabled('workspace.drawing') ? receiveDrawingPoint : undefined} /> : <div className="gs-start"><span>GEOSPACE / GIS</span><h1>从一个地图工程开始</h1><p>把数据、分析过程和成果保存在同一个工程中。</p><ol className="gs-start-steps"><li><strong>创建工程</strong><span>为这次地理分析起个名字</span></li><li><strong>添加数据</strong><span>导入矢量、栅格文件，或连接在线服务</span></li><li><strong>分析与查看成果</strong><span>选择工具或向助手描述目标，在“任务与成果”查看结果</span></li></ol><button className="gs-primary" onClick={create} disabled={!ready}>{connecting?'正在连接 GIS 服务…':'新建工程'}</button>{!ready&&!connecting&&<button onClick={()=>setDiagnosticsOpen(true)}>检查服务连接</button>}</div>}
              <FeatureWorkspace canCalculate={content?.kind==="vector"&&!!connectionStatus?.service?.features?.includes("field_calculator")} canSnapshot={!!connectionStatus?.service?.features?.includes('selection_snapshots')} canEdit={!!connectionStatus?.service?.features?.includes('feature_edits')} state={features} project={project} contents={contents} activeLayerId={selected} onTable={()=>setTable(true)}/>
              {project&&!project.layers.length&&!drawingOpen&&<section className="gs-map-onboarding" aria-label="空工程引导"><small>下一步 · 添加空间数据</small><h2>让地图有内容</h2><p>导入 GeoJSON、Shapefile 或 GeoTIFF。添加后即可定位、调整样式和开始分析。</p><div><button className="gs-primary" onClick={addData}>选择本地文件</button><button onClick={addShapeFolder}>导入 SHP 文件夹</button>{enabled('data.online')&&<button onClick={()=>openData('online')}>连接在线数据</button>}</div><small>选择文件夹可自动匹配 SHP 配套文件，也可多选文件或导入 ZIP。</small></section>}
              {identify?.__gsProperties&&!features.panel&&<FeatureInfo value={identify} onClose={()=>setIdentify(null)}/>}
              {features.edit&&!features.panel&&<div className="gs-edit-capsule"><span>几何编辑 · {Object.keys(features.changes).length} 处未保存</span><button onClick={()=>features.setPanel(true)}>编辑面板</button><button disabled={features.busy||!Object.keys(features.changes).length} onClick={features.save}>保存</button><button disabled={features.busy||!features.history.length} onClick={features.undo}>撤销</button><button disabled={features.busy} onClick={features.cancel}>取消</button></div>}
            </section>
            {visibleLayout.tableVisible && active && content && content.kind!=='wms' && <AttributeTable resourceKey={JSON.stringify(active.resource)} onAttributeEdit={content.kind==='vector'&&connectionStatus?.service?.features?.includes('attribute_editing')?attributes.apply:undefined} editHistory={attributes.history} attributeBusy={attributes.busy} attributeError={attributes.error} onCalculate={connectionStatus?.service?.features?.includes("field_calculator")?()=>features.openCalculation(active.id):undefined} onExport={()=>features.openSelectionAction("export")} onAnalyze={()=>features.openSelectionAction("analyze")} canSnapshot={!!connectionStatus?.service?.features?.includes("selection_snapshots")} selectedIndices={features.selection.filter((h:any)=>h.layerId===active.id).map((h:any)=>h.index)} onSelectionChange={(indices:number[])=>features.selectLayer(active.id,indices)} selectionDisabled={!!features.edit} onZoomSelection={index=>{if(index!==undefined)features.selectLayer(active.id,[index]);setSelectionFit(value=>value+1);}} onQuery={features.openQuery} onLocation={features.openLocation} key={active.id} name={active.name} geojson={content?.geojson} kind={content?.kind||'vector'} onClose={()=>setTable(false)} height={visibleLayout.tableHeight} maxHeight={Math.min(640,viewportSize.height-120)} onHeightChange={value=>layoutValue('tableHeight',value)}/>}
          </div>
          {styleOpen&&active&&<aside className="gs-layer-style-panel" aria-label="图层样式">
            <header className="gs-panel-header">
              <h2>图层样式</h2>
              <div className="gs-panel-header-actions">
                {dockedToolEntries.length>0&&<button type="button" className="gs-panel-switch-btn" onClick={()=>setStyleOpen(false)}>工具 ({dockedToolEntries.length})</button>}
                <button className="gs-panel-close" aria-label="隐藏图层样式" onClick={()=>setStyleOpen(false)}>×</button>
              </div>
            </header>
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
                :<VectorStyleEditor geometryTypes={content.descriptor?.geometry_types} geojson={content.geojson} value={displayStyle} viewMode={renderProject?.view.mode||'2d'} onChange={patch=>editStyle(active,patch)}/>}
              {content&&content.kind!=='wms'&&<div className="gs-style-file-actions">
                <button type="button" onClick={()=>styleFileInput.current?.click()}>导入 .qml/.lyrx</button>
                <button type="button" onClick={()=>void exportStyleFile('qml')}>导出 .qml</button>
                <button type="button" onClick={()=>void exportStyleFile('lyrx')}>导出 .lyrx</button>
              </div>}
              {styleFileNotice&&<p className="gs-muted" role="status">{styleFileNotice}</p>}
              </fieldset>
            </div>
          </aside>}
          {project&&dockedToolEntries.length>0&&<aside className="gs-tool-dock-panel" aria-label="分析工具面板" hidden={Boolean(styleOpen&&active)}>
            {dockedToolEntries.length>1&&<div className="gs-tool-dock-tabs" role="tablist" aria-label="已打开的分析工具">
              {dockedToolEntries.map(({id,tool})=><div key={id} className={'gs-tool-dock-tab'+(id===currentDockedToolId?' active':'')}>
                <button type="button" role="tab" aria-selected={id===currentDockedToolId} onClick={()=>setActiveDockedTool(id)}>{toolName(tool)}</button>
                <button type="button" aria-label={'关闭 '+toolName(tool)} onClick={()=>closeTool(id)}>×</button>
              </div>)}
            </div>}
            {dockedToolEntries.map(({id,tool})=><div key={id} className="gs-tool-dock-item" data-docked hidden={id!==currentDockedToolId}>
              <ToolDialog dockedRight onToggleFloat={()=>toggleToolFloat(id)} offset={0} onViewTask={viewSubmittedTask} selection={features.selection} onUseSelection={(layerId:string,toolId:string)=>features.openSelectionAction('analyze',layerId,toolId)} initialLayerId={selected} defaultImplementation={preferred[tool.id]} tool={tool} project={project} contents={contents} onClose={()=>closeTool(id)} onAccepted={()=>void refresh(project.id)}/>
            </div>)}
          </aside>}
          </div>
          {project&&<details className="gs-map-legend" hidden={!legend&&!rasterLegend} aria-label="地图图例">
            <summary>{active?.name} · 图例</summary>
            <div className="gs-map-legend-content">
              {legend?<VectorLegend model={legend} compact/>:rasterLegend&&<RasterLegend data={rasterLegend} descriptor={content.descriptor} band={rasterPreviewStyle!.band}/>}
            </div>
          </details>}
          <footer className="gs-status gs-map-status">
            <div className="gs-map-selection-status">
              <span>{active?.name||'未选择图层'} · {features.edit?'几何编辑':drawingOpen?'绘制':features.mode==='box'?'框选':'点选'}{renderProject?.view.mode==='3d'&&(renderProject.view.vertical_exaggeration??1)!==1&&' · 高程 ×'+renderProject.view.vertical_exaggeration}{renderProject?.view.mode==='3d'&&Boolean(renderProject.view.elevation_base)&&` · 基准 ${renderProject.view.elevation_base} m`}</span>
              <span>已选 {features.selection.length}</span>
              <button className="gs-task-status" disabled={!features.selection.length} onClick={()=>setSelectionFit(value=>value+1)}>缩放至选中</button>
              <button className="gs-task-status" disabled={!features.selection.length||!!features.edit} onClick={()=>features.select([])}>清除</button>
            </div>
            <div className="gs-map-view-status">
              <span className="gs-coordinate-readout" ref={coordinateTarget} aria-label="鼠标坐标"/>
              <span className="gs-map-scale" ref={setScaleTarget} aria-label="地图比例尺"/>
              <button className="gs-task-status" disabled={!project||renderProject?.view.mode==='3d'} onClick={()=>setCrsOpen(true)}><CrsName code={renderProject?.view.mode==='3d'?'EPSG:4326':renderProject?.view.crs||'EPSG:3857'}/></button>
            </div>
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
            {dataSource==='layers'&&<div className="gs-workspace-scroll gs-data-layers-view"><div className="gs-page-container"><header className="gs-page-head"><div><h2>工程图层与数据</h2><p className="gs-muted">当前工程共 {project.layers.length} 个图层，可直接定位到地图或重新绑定本地数据源。</p></div><div><button onClick={addShapeFolder}>导入 SHP 文件夹</button> <button className="gs-primary" onClick={addData}>＋ 导入数据</button></div></header>{!project.layers.length?<WorkspaceMessage title="当前工程暂无图层" hint="导入 GeoJSON、Shapefile、GeoPackage 或 GeoTIFF 后，将显示在此列表中。"><button className="gs-primary" onClick={addData}>＋ 导入数据</button></WorkspaceMessage>:<div className="gs-source-list">{project.layers.map(layer=>{const kind=layer.resource.kind==='wms'?'wms':contents[layer.id]?.kind||(layer.resource.kind==='raster'?'raster':'vector');const kindLabel=kind==='wms'?'WMS':kind==='raster'?'栅格':'矢量';const desc=contents[layer.id]?.descriptor;const meta=[desc?.source_crs||desc?.crs,desc?.feature_count!==undefined?desc.feature_count+' 要素':desc?.count?desc.count+' 波段':null].filter(Boolean).join(' · ')||'已载入';return <article className="gs-source-row" key={layer.id}><div className="gs-source-info"><strong>{layer.name}</strong><div className="gs-source-meta"><span className={'gs-kind-badge gs-kind-'+kind}>{kindLabel}</span><small>{meta}</small></div></div><div className="gs-source-actions"><button onClick={()=>{navigate('map');setSelected(layer.id);locate(layer.id);}}>在地图查看</button><button disabled={!connectionStatus?.service?.features?.includes('layer_resource_rebind')} onClick={()=>startRebind(layer)}>重新绑定</button></div></article>;})}</div>}</div></div>}
            {sources.find(source=>source.id===dataSource)?.disabled&&<WorkspaceMessage title="该数据源当前不可用"/>}
          </DataHubWorkspace>:<WorkspaceMessage title="先选择一个工程"/>)}
        </section>
        <section className="gs-workspace-page" aria-label="地理建模工作区" hidden={workspace!=='modeling'}><Dock>{visited.has('modeling')&&enabled('workflow.models')&&project&&<ModelBuilder key={'ModelBuilder:'+project.id} project={project} contents={contents} onAuthorizeBrowserRun={(id:string)=>setAuthorizedBrowserRuns(old=>new Set([...old,id]))} embedded headerActions={modelingEmbedded?scopedHeaderActions:null} onToggleAssistant={toggleAssistant} assistantOpen={rightVisible} onClose={()=>navigate('map')} onAccepted={()=>void refresh(project.id)} onShowResult={showResult}/>}{(!project||!enabled('workflow.models'))&&<WorkspaceMessage title={project?EXTENSION_DISABLED_MESSAGE:'先选择一个工程'}/>}</Dock></section>
        <section aria-label="遥感影像工作区" className="gs-workspace-page" hidden={workspace!=='imagery'}>
          {visited.has('imagery') && (project ? <ImageryWorkspace key={project.id} entries={catalogTools.filter(entry=>entry.catalog?.boxId==='imagery')}
            project={project} contents={contents} selected={selected} onImport={()=>upload.current?.click()}
            onOpenCloud={source=>openData(source)} geeEnabled={!sources.find(s=>s.id==='gee')?.disabled} stacEnabled={!sources.find(s=>s.id==='stac')?.disabled}
            onAccepted={()=>void refresh(project.id)} onViewTask={viewSubmittedTask}/> : <WorkspaceMessage title="先选择一个工程"/>)}
        </section>
        <section aria-label="专题图制作工作区" className="gs-workspace-page" hidden={workspace!=='cartography'}>
      <div className="gs-studio-head">
        <strong>学术制图工作室</strong>
        <button aria-pressed={!studio} onClick={()=>setStudio(false)}>专题地图</button>
        <button aria-pressed={studio===true} onClick={()=>setStudio(true)}>统计图与组合排版</button>
        <button aria-pressed={studio==='plate'} onClick={()=>setStudio('plate')}>论文图版</button>
      </div>
      {visited.has('cartography')&&project&&<>
        <div hidden={studio!=='plate'} className="gs-studio-host">
          {enabled('map.cartography')&&visited.has('cartography')&&<PublicationStudio project={project} contents={contents} active={workspace==='cartography'&&studio==='plate'} incoming={incoming} key={project.id+':'+incoming?.stamp}/>}
        </div>
        <div hidden={studio!==true} className="gs-studio-host">
          {enabled('map.cartography')&&<FigureStudio key={project.id+':'+(studioSource?.id||'')} tasks={tasks} active={workspace==='cartography'&&studio===true}
             source={studioSource?.project===project.id?studioSource:undefined}/>}
        </div>
        <div hidden={!!studio} className="gs-split-workspace gs-cartography-workspace">
        <div className="gs-cartography-controls">
          <div className="gs-source-navigation gs-horizontal"><button aria-pressed={mapToolId==='map.thematic'} onClick={()=>{setMapRevision(null);setMapToolId('map.thematic');}}>矢量专题图</button><button aria-pressed={mapToolId==='map.raster'} onClick={()=>{setMapRevision(null);setMapToolId('map.raster');}}>栅格专题图</button></div>
          <Dock>{mapTool?<CartographyDialog key={project.id+':'+mapTool.id+':'+(mapRevision?.nonce||0)} revisionTask={mapRevision?.task} tool={mapTool} project={project} contents={contents} offset={0} initialLayerId={selected} onClose={()=>navigate('map')} onViewTask={viewSubmittedTask} onAccepted={task=>{setRenderTaskId(task.id);void refresh(project.id);}}/>:<WorkspaceMessage title="没有可用的制图工具"/>}</Dock>
        </div>
        <div className="gs-cartography-result">
          <Dock>{renderArtifact?<MapPreview artifactId={renderArtifact} onClose={()=>{setRenderTaskId(null);setMapPreview(null);}}/>:<WorkspaceMessage title={stopped?(renderTask?.status==='failed'?'专题图生成失败':'已取消生成专题图'):renderTaskId?'正在生成专题图':'专题图预览'} hint={stopped?'可复制本次参数，修订后重新生成。':renderTaskId?'正在渲染地图版式与图例，完成后将自动在此展示。':'在左侧选择数据图层与配色方案，点击“生成地图”后可在此预览并下载高清成果。'}>{renderTask?.error&&<p className="gs-error" role="alert">{renderTask.error}</p>}</WorkspaceMessage>}</Dock>
          {renderTask&&(renderTask.status==='succeeded'||stopped)&&<div className="gs-cartography-history"><button onClick={()=>{setMapToolId(renderTask.request.tool_id);setMapRevision({task:renderTask,nonce:Date.now()});}}>复制历史参数并修订</button></div>}{mapTasks.length>0&&<div className="gs-cartography-history" role="group" aria-label="历史成图">{mapTasks.map(task=><button key={task.id} aria-pressed={task.id===renderTaskId} onClick={()=>setRenderTaskId(task.id)}><strong>{task.request.output_name||'专题图'}</strong><small>{task.status==='succeeded'?'已生成':task.status==='failed'?'失败':task.status==='cancelled'?'已取消':'等待成图'}</small></button>)}</div>}
        </div>
      </div></>}
      {!project&&<WorkspaceMessage title="请先选择或新建工程"/>}
    </section>
        <section className="gs-workspace-page" aria-label="任务与成果工作区" hidden={workspace!=='tasks'}>
          {visited.has('tasks')&&<div className="gs-split-workspace gs-tasks-workspace">
            <div className="gs-tasks-content">{project?<TaskPanel key={'TaskPanel:'+project.id} layers={project.layers} more={hasMore} onMore={moreTasks}
              onPublish={async task=>{
                const id=project.id;
                await api('POST','/v1/projects/'+id+'/layers',{resource:task.output_resource,name:task.request.output_name||'分析成果'});
                if(requested.current===id)await refresh(id,true);
              }}
              tasks={tasks} tools={tools} contents={contents} notice={resultNotice} focusTask={taskFocus} pythonEnabled={enabled('python.gis')} onReplay={replayTask} onOtsu={otsuTool?analyzeIndex:undefined} onResult={id=>void showResult(id)} onDiagnostics={id=>selectTaskDetail('diagnostic',id)} onReport={id=>selectTaskDetail('report',id)} onPython={id=>selectTaskDetail('python',id)} onTable={id=>selectTaskDetail('database',id)} onMap={id=>selectTaskDetail('map',id)} onDownload={task=>void download('/v1/artifacts/'+task.artifact_id,(task.request.output_name||'GIS成果')+'.json').catch(failure)} onCancel={async id=>{const origin=project.id;await api('POST','/v1/projects/'+origin+'/tasks/'+id+'/cancel');if(requested.current===origin)await refresh(origin);}}/>:<p className="gs-empty">新建或选择工程后，在这里查看任务与成果。</p>}</div>
            <Dock>{analysisReport&&<AnalysisReportDialog onStudio={project&&enabled('map.cartography')?(table,title)=>{
              setStudioSource({table,title,id:analysisReport,project:project.id});setStudio(true);navigate('cartography');
            }:undefined} artifactId={analysisReport} task={reportTask} canPackage={canPackage && canResearch} onClose={()=>setAnalysisReport(null)}/>}{diagnosticTaskId&&project&&<TaskDiagnostics projectId={project.id} taskId={diagnosticTaskId} onClose={()=>setDiagnosticTaskId(null)}/>}
              {databaseOpen&&databaseTaskId&&<DatabaseArtifactWindow error={databaseResultError} artifact={databaseArtifact} onClose={()=>setDatabaseOpen(false)}/>}
              {mapPreview&&<MapPreview artifactId={mapPreview} onClose={()=>setMapPreview(null)}/>}
              {pythonTaskId&&pythonOpen&&project&&enabled('python.gis')&&<PythonGisDialog key={'python:'+project.id} project={project} contents={contents} tasks={tasks} initialTaskId={pythonTaskId} onClose={()=>setPythonOpen(false)} onChanged={()=>refresh(project.id)}/>}
              {!analysisReport&&!diagnosticTaskId&&!databaseOpen&&!mapPreview&&!pythonTaskId&&<WorkspaceMessage title="选择任务以查看成果或诊断" hint="点击左侧任务卡片中的统计报告、专题地图、Python 输出或失败诊断按钮，即可在此直接检视。"/>}
            </Dock>
          </div>}
        </section>
        <section className="gs-workspace-page gs-workspace-scroll" aria-label="插件与引擎工作区" hidden={workspace!=='extensions'}>
          {visited.has('extensions')&&<div className="gs-page-container gs-extensions-page">{extensionsPanel?.(updateExtensions)}<section className="gs-section-block"><h2>计算引擎与运行环境</h2><Dock><ServiceDiagnostics status={connectionStatus} connecting={connecting} onCheck={()=>setConnectionRetry(value=>value+1)} onClose={()=>navigate('map')}/></Dock></section></div>}
        </section>
        {modelSettings&&<section className="gs-workspace-page gs-workspace-scroll" aria-label="模型配置工作区" hidden={workspace!=='model-config'}>{visited.has('model-config')&&<div className="gs-page-container">{modelSettings}</div>}</section>}
        <section className="gs-workspace-page gs-workspace-scroll" aria-label="工程与设置工作区" hidden={workspace!=='settings'}>
          <div className="gs-page-container gs-settings-page">
            <header className="gs-page-head"><div><h2>工程与工作台设置</h2><p className="gs-muted">管理当前 GIS 工程档案、工程包备份与默认地图视图布局。</p></div></header>
            <div className="gs-settings-grid">
              <article className="gs-settings-card">
                <h3>工程管理</h3><button disabled={!project} onClick={()=>showLibrary()}>工程资源管理器</button>
                <p className="gs-settings-summary">{project ? `${project.name} · ${project.layers.length} 个图层 · 修订 ${project.revision}` : '尚未选择工程'}</p>
                <div className="gs-settings-actions">
                  <button className="gs-primary" onClick={create} disabled={!ready}>新建工程</button>
                  <button onClick={()=>setPackageMode('import')} disabled={!ready||!canPackage}>打开工程包…</button>
                  <button onClick={()=>setPackageMode('export')} disabled={!project||!canPackage}>保存工程包…</button>
                </div>
              </article>
              <article className="gs-settings-card">
                <h3>界面与地图</h3>
                <p className="gs-settings-summary">{renderProject ? <>{renderProject.view.mode === '3d' ? '三维地球' : '二维地图'} · <CrsName code={renderProject.view.mode === '3d' ? 'EPSG:4326' : renderProject.view.crs || 'EPSG:3857'}/></> : '默认工作台视图'}</p>
                <div className="gs-settings-actions">
                  <button onClick={()=>setCrsOpen(true)} disabled={!project||renderProject?.view.mode==='3d'}>二维地图坐标系</button>
                  <button onClick={()=>setLayout({...DEFAULT_PANEL_LAYOUT})}>恢复默认布局</button>
                  <button onClick={()=>setDiagnosticsOpen(true)}>GIS 服务检查</button>
                </div>
              </article>
            </div>
          </div>
        </section>
      </div>
      {!agent&&rightVisible&&<button className="gs-assistant-scrim" tabIndex={-1} onClick={closeAssistant} aria-label="关闭助手抽屉"/>}
      {!agent&&rightVisible&&<PanelResize axis="horizontal" direction={-1} label="调整助手栏宽度" value={layout.rightWidth} min={PANEL_LIMITS.rightWidth.min} max={rightMaximum} defaultValue={DEFAULT_PANEL_LAYOUT.rightWidth} onChange={value=>layoutValue('rightWidth',value)}/>}
      <aside className="gs-right gs-right-conversation gs-assistant-drawer" aria-label="GIS 助手" style={{width:layout.rightWidth}} hidden={!rightVisible}>
        <header className="gs-panel-header"><h2>GIS 助手</h2><button className="gs-panel-close" aria-label="隐藏GIS助手栏" onClick={closeAssistant}>×</button></header>
        <div className="gs-assistant-content">{enabled('assistant.gis')?
          <AgentFrame onVectorAdded={async receipt=>{
            if(requested.current!==receipt.project_id)return;
            await refresh(receipt.project_id);
            if(requested.current===receipt.project_id){setSelected(receipt.layer_id);locate(receipt.layer_id)}
          }} dimension={globeEnabled&&project&&<button disabled={modeChanging||!!features.edit||drawingOpen} onClick={()=>void changeMode(renderProject?.view.mode==='3d'?'2d':'3d')}>{renderProject?.view.mode==='3d'?'返回二维':'进入三维'}</button>} port={mapLink} key={host==='web'?project?.id||'none':'host'} project={project} projects={projects} full={agent} split={split} contents={contents}
            choose={id=>void choose(id)} create={create} upload={addData} drop={files=>{setRebindTarget(null);queueImports(files)}}
            leave={next=>{agentMode(false);navigate(next)}} toggleMap={()=>{navigate('map');setSplit(!split)}}>
           {channel=><AssistantStudio key={channel.id} project={project} visible={rightVisible} activeLayer={project?.layers.find(l=>l.id===selected)?.name} selectionCount={features.selection.filter(hit=>hit.layerId===selected).length} onOpen={(pid,tid,action)=>{if(agent)agentMode(false);void openAssistantTarget(pid,tid,action)}}>{renderAssistant(project,{agentDraft,channel})}</AssistantStudio>}</AgentFrame>:<><p className="gs-muted">{EXTENSION_DISABLED_MESSAGE}</p>{agent&&<button onClick={()=>agentMode(false)}>返回工作台</button>}</>}</div>
      </aside>
      {taskNotice&&<div className="gs-task-toast" role="status">
        <span>{taskNotice.request.output_name||'GIS 分析'}{taskNotice.empty_result?' · 结果为空':taskNotice.publication_error?' · 已计算，未加入地图':taskNotice.status==='succeeded'?'已完成':'失败'}</span>
        {taskNotice.output_layer_id?<button onClick={()=>{void showResult(taskNotice.output_layer_id!);setTaskNotice(null);}}>在地图定位</button>
          :<button onClick={()=>{navigate('tasks');if(taskNotice.status==='failed')selectTaskDetail('diagnostic',taskNotice.id);setTaskNotice(null);}}>查看任务</button>}
        <button aria-label="关闭任务提示" onClick={()=>setTaskNotice(null)}>×</button>
      </div>}
      </div>
    </div>
    {project&&exportLayer&&contents[exportLayer.id]&&<LayerExportDialog projectId={project.id} layer={exportLayer} content={contents[exportLayer.id]} onClose={()=>setExportLayer(null)}/>}
    {library&&project&&<ProjectLibrary key={project.id} project={project} initialFiles={library.files} initialLayers={library.layers} contents={contents} onClose={()=>setLibrary(null)} refresh={()=>refresh(project.id,true)}/>}
    {pendingRemoval&&<ModelConfirmation title="移除图层" message={'移除图层「'+pendingRemoval.name+'」？源数据仍会保留。'+(panes.workspace?'影响图面：'+panes.workspace.panes.filter(p=>p.layers.some(l=>l.layer_id===pendingRemoval.id)).map(p=>p.name).join('、'):'')} onConfirm={()=>{void remove(pendingRemoval);setPendingRemoval(null);}} onCancel={()=>setPendingRemoval(null)}/>}
    <input ref={upload} type="file" multiple accept=".shp,.shx,.dbf,.prj,.cpg,.qpj,.qix,.sbn,.sbx,.geojson,.json,.gpkg,.kml,.gml,.gpx,.fgb,.csv,.xls,.xlsx,.zip,.tif,.tiff,.img,.jp2,.dem,.asc" hidden onChange={e => { queueImports(Array.from(e.target.files||[])); e.target.value = ''; }} />
    <input ref={shapeFolder} type="file" aria-label="导入 SHP 文件夹" hidden multiple {...{webkitdirectory:''}} onChange={e=>{
      const groups=folderGroups(Array.from(e.currentTarget.files||[]));
      e.currentTarget.value='';
      if(!groups.length){setError('所选文件夹没有 SHP 文件，请检查数据目录。');return;}
      queueImports(groups.flat());
    }}/>
    <input ref={rebindUpload} aria-label="选择重新绑定的源文件" type="file" multiple accept=".shp,.shx,.dbf,.prj,.cpg,.geojson,.json,.gpkg,.kml,.gml,.gpx,.fgb,.csv,.zip,.tif,.tiff,.img,.jp2,.dem,.asc" hidden onChange={e=>{setUploadFiles(Array.from(e.target.files||[]));e.target.value='';}}/>
    <input ref={styleFileInput} aria-label="选择桌面样式文件" type="file" accept=".qml,.lyrx" hidden onChange={e=>{const f=e.target.files?.[0];e.target.value='';if(f)void importStyleFile(f);}}/>
  <div className="gs-window-layer" aria-label="工作台浮动窗口">
    {onMap&&project&&features.calculationAction&&<FieldCalculator key={features.calculationAction.id} action={features.calculationAction} project={project} contents={contents} editing={!!features.edit} onClose={()=>features.setCalculationAction(null)} onApplied={features.acceptAttributes} onStart={features.beginAttributes} onFinished={features.finishAttributes}/>}
    {onMap&&project&&features.selectionAction&&<SelectionActionsPanel key={'selection:'+project.id+':'+features.selectionAction.id} action={features.selectionAction} project={project} contents={contents} tools={availableTools} editing={!!features.edit} onViewTask={viewSubmittedTask} onClose={()=>features.setSelectionAction(null)} onAccepted={async(receipt:any,show:boolean)=>{const id=project.id;await refresh(id);if(requested.current===id&&show){setSelected(receipt.layer_id);setTable(true);}}}/>}
    {onMap&&project&&features.locationOpen&&<LocationSelectionPanel key={'location:'+project.id} project={project} contents={contents} activeLayerId={selected} selection={features.selection} editing={!!features.edit} onApply={features.selectLayer} onClose={()=>features.setLocationOpen(false)} onTable={layerId=>{setSelected(layerId);setTable(true);}}/>}
    {onMap&&project&&features.queryOpen&&<AttributeSelectionPanel key={project.id} project={project} contents={contents} activeLayerId={selected} selection={features.selection} editing={!!features.edit} onApply={features.selectLayer} onClose={()=>features.setQueryOpen(false)} onTable={layerId=>{setSelected(layerId);setTable(true);}}/>}
    {onMap && project && replay && replay.project_id===project.id && replayTool &&
      <ToolDialog key={'replay:'+replay.id} replay={replay} tool={replayTool} project={project} contents={contents}
        defaultImplementation={replay.request.implementation_id || 'python'} offset={0}
        onClose={()=>setReplay(null)} onViewTask={viewSubmittedTask} onAccepted={(task?:Task)=>{
          if(task){setReplay(null);viewSubmittedTask(task.id);}
          else void refresh(project.id);
        }}/>}
    {onMap && project && otsuTool && otsuSource && <ToolDialog key={'otsu:'+otsuSource.resource.id} tool={otsuTool}
      offset={0} project={project} contents={contents} initialLayerId={otsuSource.id}
      fixedSelection={{field:'source',layerId:otsuSource.id,resource:otsuSource.resource}}
      onClose={()=>setOtsuSource(null)} onAccepted={(task?:Task)=>{
        if(task){setOtsuSource(null);viewSubmittedTask(task.id);}
        else void refresh(project.id);
      }} onViewTask={viewSubmittedTask}/>}
    {onMap && project && floatingToolEntries.map(({id,tool},index)=><ToolDialog key={id} offset={index} onToggleFloat={()=>toggleToolFloat(id)} onViewTask={viewSubmittedTask} selection={features.selection} onUseSelection={(layerId:string,toolId:string)=>features.openSelectionAction('analyze',layerId,toolId)} initialLayerId={selected} defaultImplementation={preferred[tool.id]} tool={tool} project={project} contents={contents} onClose={()=>closeTool(id)} onAccepted={()=>void refresh(project.id)}/>)}
    {onMap && drawingOpen && enabled('workspace.drawing') && project && <DrawingPanel projectId={project.id} onClose={() => { setDrawingOpen(false); setDrawingDraft(null); drawingHandler.current=null; }} onRegisterHandler={registerDrawing} onPreview={setDrawingDraft} onSaved={async receipt => { await refresh(receipt.project_id); if (requested.current === receipt.project_id) { setSelected(receipt.layer_id); locate(receipt.layer_id); } }} />}
    {uploadFiles.length > 0 && project && <FileImportDialog onLibrary={picked=>{showLibrary(picked);setUploadFiles(importQueue[0]||[]);setQueuePaused(!!importQueue.length);setImportQueue(importQueue.slice(1));}} paused={queuePaused} onPause={importQueue.length&&!rebindTarget?()=>setQueuePaused(true):undefined} targetCrs={activeView?.crs} key={project.id + ':'+importQueue.length+uploadFiles.map(file=>file.name).join(',')} files={uploadFiles} rebindName={rebindTarget?.name} onClose={() => {setUploadFiles([]);setImportQueue([]);setQueuePaused(false);setRebindTarget(null);}}
        panes={panes.workspace?.panes.slice(0,paneCounts[panes.workspace.layout])} activePane={panes.active?.id} onTarget={activatePane}
        choices={batchChoice.current} remaining={importQueue.length} onNext={importQueue.length?()=>{setUploadFiles(importQueue[0]);setImportQueue(importQueue.slice(1));}:undefined} onImported={rebindTarget?rebindImported:addImported} />}
    {onMap && qgisOpen && enabled('qgis.processing') && <QgisCatalog onRun={setQgisAlgorithm} onClose={() => setQgisOpen(false)} onBuffer={() => { setPreferred(v => ({ ...v, 'vector.buffer': 'qgis' })); openTool('vector.buffer'); setQgisOpen(false); }} />}
    {diagnosticsOpen&&<ServiceDiagnostics status={connectionStatus} connecting={connecting} onCheck={()=>setConnectionRetry(value=>value+1)} onClose={()=>setDiagnosticsOpen(false)}/>}
  {onMap&&!pythonTaskId&&pythonOpen&&project&&enabled('python.gis')&&<PythonGisDialog key={'python:'+project.id} project={project} contents={contents} tasks={tasks} initialTaskId={pythonTaskId} onClose={()=>setPythonOpen(false)} onChanged={()=>refresh(project.id)}/>}
  {packageMode&&enabled('workspace.packages')&&<ProjectPackageDialog mode={packageMode} project={project} onClose={()=>setPackageMode(null)} onBeforeExport={prepareProjectPackage} onImported={async receipt=>{setProjects(old=>[receipt.project,...old.filter(value=>value.id!==receipt.project.id)]);await choose(receipt.project.id);if(current.current?.id!==receipt.project.id)throw new Error('工程已导入，请从工程列表重新打开');}}/>}
  {createOpen&&<ProjectDialog onCreate={createProject} onClose={()=>setCreateOpen(false)}/>}
  {crsOpen&&project&&<CrsDialog key={'CrsDialog:'+project.id} current={activeView?.crs||'EPSG:3857'} onApply={changeCrs} onClose={()=>setCrsOpen(false)}/>}
  {onMap && qgisAlgorithm && enabled('qgis.processing') && project && <QgisRunDialog algorithmId={qgisAlgorithm} project={project} contents={contents} initialLayerId={selected} onClose={()=>setQgisAlgorithm(null)} onAccepted={()=>refresh(project.id)} />}</div></main>;
}
