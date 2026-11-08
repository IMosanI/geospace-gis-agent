import proj4 from 'proj4';
import {validateBrowserCrs} from './crsCatalog.mjs';
import { register } from 'ol/proj/proj4.js';
import { get as getProjection, transform, transformExtent } from 'ol/proj.js';
export function registerProjection(info) {
  if (!info || !/^EPSG:[0-9]{4,6}$/.test(info.code) || typeof info.proj4!=='string') throw new Error('地图坐标系定义无效');
  validateBrowserCrs(info);
  proj4.defs(info.code,info.proj4);register(proj4);
  const projection=getProjection(info.code);if(!projection)throw new Error('地图坐标系无法注册');
  if(info.area?.length===4&&info.area.every(Number.isFinite)){
    projection.setWorldExtent(info.area);
    const extent=transformExtent(info.area,'EPSG:4326',projection,16);
    if(extent.every(Number.isFinite)&&extent[2]>extent[0]&&extent[3]>extent[1])projection.setExtent(extent);
  }
  return projection;
}
export function geographicCenter(coordinate, projection) {
 const value=transform(normalizeProjectedCoordinate(coordinate,projection),projection,'EPSG:4326');
 if(!value.every(Number.isFinite)||Math.abs(value[1])>90)throw new Error('当前地图位置超出坐标系适用范围');
 return [((value[0]+180)%360+360)%360-180, value[1]];
}
export function displayCenter(center,projection) {
 const value=transform(center,'EPSG:4326',projection);
 if(!value.every(Number.isFinite))throw new Error('工程中心超出所选坐标系范围，请先定位到数据所在区域');
 return value;
}

export function normalizeProjectedCoordinate(coordinate,projection) {
 if(!Array.isArray(coordinate)||coordinate.length<2||!coordinate.every(Number.isFinite))throw new Error('地图坐标无效');
 const result=coordinate.slice(),extent=projection?.getExtent?.(),width=extent&&extent[2]-extent[0];
 if(projection?.canWrapX?.()&&Number.isFinite(width)&&width>0)result[0]=((result[0]-extent[0])%width+width)%width+extent[0];
 return result;
}
export function coordinateInformation(coordinate,projection) {
 const native=normalizeProjectedCoordinate(coordinate,projection),geographic=geographicCenter(native,projection),units=projection.getUnits();
 const info={地图坐标系:projection.getCode(),坐标类型:units==='degrees'?'地理坐标系':'投影坐标系',单位:units==='degrees'?'度':units};
 if(units==='degrees'){info['地理坐标 X']=+native[0].toFixed(6);info['地理坐标 Y']=+native[1].toFixed(6);}
 else{info['投影坐标 X']=+native[0].toFixed(3);info['投影坐标 Y']=+native[1].toFixed(3);}
 info['WGS84 经度']=+geographic[0].toFixed(6);info['WGS84 纬度']=+geographic[1].toFixed(6);return info;
}
