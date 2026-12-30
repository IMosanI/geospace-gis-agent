import React from 'react';
import type {MapPaneProps} from './MapPaneProps';
import {PlanarMapPane} from './PlanarMapPane';
import {GlobeMapPane} from './GlobeMapPane';
// Rendering adapters share project resources; analytical tools stay in the GIS service.
export function MapPane(props:MapPaneProps){
 const {project,flags}=props;
 const scale=156543.03392804*Math.cos(project.view.center[1]*Math.PI/180)/2**project.view.zoom/.00028;
 const layers=React.useMemo(()=>project.layers.map(l=>{
   const range=flags?.[l.id]?.scale;
   return range?.[1]&&(scale<range[0]||scale>range[1])?{...l,visible:false}:l;
 }),[project.layers,flags,scale]);
 const display=flags?{...project,layers}:project;
 return project.view.mode==='3d'?<GlobeMapPane {...props} project={display}/>:<PlanarMapPane {...props} project={display}/>;
}
