import {setWorkerUrl,addProtocol,removeProtocol} from 'maplibre-gl';
import workerSource from 'geospace-globe-worker';
import {api} from './api';
import {loadTerrainTile,tilePool} from './globeTerrain.mjs';

let workerUrl;
let workerUsers=0;

/** Acquire a ref-counted MapLibre web worker and gsdem terrain protocol handler. */
export function acquireGlobeWorker(){
  if(!workerUsers)addProtocol('gsdem',tilePool((request,abort)=>loadTerrainTile(request,abort,api)));
  if(!workerUrl)workerUrl=URL.createObjectURL(new Blob([workerSource],{type:'text/javascript'}));
  setWorkerUrl(workerUrl);
  workerUsers++;
  return ()=>{
    if(--workerUsers===0&&workerUrl){
      removeProtocol('gsdem');
      URL.revokeObjectURL(workerUrl);
      workerUrl=undefined;
    }
  };
}
