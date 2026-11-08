import Rotate from 'ol/control/Rotate.js';
import {navigationIcons} from './navigationIcons.mjs';

export function createNorthControl({duration=250,target}={}) {
  const icon=document.createElement('span');icon.innerHTML=navigationIcons.compass;
  const control=new Rotate({autoHide:false,duration,target,className:'ol-rotate gs-map-north',label:icon,tipLabel:'回正：正北朝上，保持当前位置和比例尺'});
  const button=control.element.querySelector('button');
  button.setAttribute('aria-label','二维地图回正');
  return control;
}
