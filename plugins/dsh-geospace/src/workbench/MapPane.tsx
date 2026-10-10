import React from 'react';
import type {MapPaneProps} from './MapPaneProps';
import {PlanarMapPane} from './PlanarMapPane';
import {GlobeMapPane} from './GlobeMapPane';
// Rendering adapters share project resources; analytical tools stay in the GIS service.
export function MapPane(props:MapPaneProps){return props.project.view.mode==='3d'?<GlobeMapPane {...props}/>:<PlanarMapPane {...props}/>;}
