import {useMemo,useReducer} from 'react';
import type {Dispatch,SetStateAction} from 'react';
import type {Layer} from './api.ts';

type Windows = {
  windows:string[];search:string;toolbox:boolean;identify:Record<string,any>|null;
  packageMode:'import'|'export'|null;crsOpen:boolean;databaseOpen:boolean;databaseTaskId:string|undefined;
  databaseMode:'tables'|'query';analysisReport:string|null;qgisAlgorithm:string|null;mapPreview:string|null;drawingOpen:boolean;drawingDraft:any;
  onlineOpen:boolean;stacOpen:boolean;wmsOpen:boolean;geoserverOpen:boolean;uploadFiles:File[];
  rebindTarget:Layer|null;modelBuilderOpen:boolean;authorizedBrowserRuns:Set<string>;
  pythonOpen:boolean;pythonTaskId:string|undefined;qgisOpen:boolean;preferred:Record<string,string>;diagnosticTaskId:string|null;
};
type Setters = {[K in keyof Windows as `set${Capitalize<K>}`]:Dispatch<SetStateAction<Windows[K]>>};
const initial=():Windows=>({windows:[],search:'',toolbox:false,identify:null,packageMode:null,crsOpen:false,databaseOpen:false,databaseTaskId:undefined,databaseMode:'tables',analysisReport:null,qgisAlgorithm:null,mapPreview:null,drawingOpen:false,drawingDraft:null,onlineOpen:false,stacOpen:false,wmsOpen:false,geoserverOpen:false,uploadFiles:[],rebindTarget:null,modelBuilderOpen:false,authorizedBrowserRuns:new Set(),pythonOpen:false,pythonTaskId:undefined,qgisOpen:false,preferred:{},diagnosticTaskId:null});
export function useWorkbenchWindows(){
  const [state,dispatch]=useReducer((old:Windows,action:{key?:keyof Windows;value?:any})=>{
    if(!action.key)return {...initial(),search:old.search,toolbox:old.toolbox,preferred:old.preferred};
    return {...old,[action.key]:typeof action.value==='function'?action.value(old[action.key]):action.value};
  },undefined,initial);
  const setters=useMemo(()=>Object.fromEntries(Object.keys(initial()).map(key=>['set'+key[0].toUpperCase()+key.slice(1),(value:any)=>dispatch({key:key as keyof Windows,value})])) as Setters,[]);
  return {...state,...setters,resetWindows:()=>dispatch({})};
}
