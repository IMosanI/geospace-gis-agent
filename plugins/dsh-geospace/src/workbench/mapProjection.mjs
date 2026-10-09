import proj4 from 'proj4';
import { register } from 'ol/proj/proj4.js';
import { get as getProjection, transform, transformExtent } from 'ol/proj.js';
export function registerProjection(info) {
  if (!info || !/^EPSG:[0-9]{4,6}$/.test(info.code) || typeof info.proj4!=='string') throw new Error('地图坐标系定义无效');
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
 const value=transform(coordinate,projection,'EPSG:4326');
 if(!value.every(Number.isFinite)||Math.abs(value[1])>90)throw new Error('当前地图位置超出坐标系适用范围');
 return [((value[0]+180)%360+360)%360-180, value[1]];
}
export function displayCenter(center,projection) {
 const value=transform(center,'EPSG:4326',projection);
 if(!value.every(Number.isFinite))throw new Error('工程中心超出所选坐标系范围，请先定位到数据所在区域');
 return value;
}
