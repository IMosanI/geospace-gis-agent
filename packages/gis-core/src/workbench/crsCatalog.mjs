import proj4 from 'proj4';
export const PAGE_SIZE=40;
export function catalogPath(kind,search='',offset=0){return '/v1/crs/catalog?'+new URLSearchParams({kind,search:search.trim(),limit:String(PAGE_SIZE),offset:String(offset)});}
export function normalizeCrsCode(code){return code.trim().toUpperCase();}
export function describeCrs(info){if(!info)return '';const base=info.baseGeographicCrs;return info.code+' · '+info.name+' · 单位：'+info.units+(base?' · 地理基准：'+base.name+(base.code?' ('+base.code+')':''):'');}

export function browserUnsupportedReason(info) {
 if (!info) return '坐标系定义无效';
 if (info.supported === false) return info.unsupportedReason || '此坐标系当前不可用';
 if (info.geographic && (info.axisUnits || [info.units]).some(unit => unit !== 'degree')) return '浏览器地图暂不支持使用非度角度单位的地理坐标系';
 const method=info.proj4Method || /(?:^|\s)\+proj=([^\s]+)/.exec(info.proj4 || '')?.[1];
 if (!method || !proj4.Proj.projections.get(method)) return '浏览器地图暂不支持此投影方法：'+(method || '未知');
 return null;
}
export function validateBrowserCrs(info) {
 const reason=browserUnsupportedReason(info);
 if(reason) throw new Error(reason);
 try { new proj4.Proj(info.proj4); } catch { throw new Error('浏览器地图无法解析此坐标系定义'); }
 return info;
}
