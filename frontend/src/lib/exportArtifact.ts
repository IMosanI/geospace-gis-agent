import type { Artifact } from '../types';
import { assetUrl } from './api';
import { exportPayload } from './workflow';
export function exportArtifact(artifact:Artifact,name:string){
 if(artifact.type==='RasterResult'||artifact.type==='MapLayout'){const a=document.createElement('a');a.href=assetUrl(artifact.download_url);a.download=artifact.type==='RasterResult'?'geospace-result.tif':'geospace-map.svg';a.click();}
 else exportPayload(artifact,name,artifact.type==='DatasetSummary');
}
