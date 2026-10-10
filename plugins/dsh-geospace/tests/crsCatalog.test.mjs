import test from 'node:test';
import assert from 'node:assert/strict';
import {catalogPath,normalizeCrsCode,describeCrs,PAGE_SIZE} from '../src/workbench/crsCatalog.mjs';
test('catalog search is encoded and includes explicit page and CRS category',()=>{const url=new URL(catalogPath('projected',' WGS 84 / UTM & zone ',40),'http://local');assert.equal(url.pathname,'/v1/crs/catalog');assert.equal(url.searchParams.get('search'),'WGS 84 / UTM & zone');assert.equal(url.searchParams.get('kind'),'projected');assert.equal(url.searchParams.get('limit'),String(PAGE_SIZE));assert.equal(url.searchParams.get('offset'),'40');});
test('CRS labels retain foot units and base geographic authority',()=>{const label=describeCrs({code:'EPSG:2263',name:'NAD83 / New York Long Island (ftUS)',units:'US survey foot',baseGeographicCrs:{name:'NAD83',code:'EPSG:4269'}});assert.match(label,/US survey foot/);assert.match(label,/NAD83 \(EPSG:4269\)/);assert.equal(normalizeCrsCode(' epsg:4490 '),'EPSG:4490');});
import {browserUnsupportedReason,validateBrowserCrs} from '../src/workbench/crsCatalog.mjs';
test('browser support checks real installed methods and geographic units',()=>{
 assert.equal(browserUnsupportedReason({proj4Method:'utm',geographic:false}),null);
 assert.match(browserUnsupportedReason({proj4Method:'nonexistent_projection'}),/不支持此投影方法/);
 assert.match(browserUnsupportedReason({proj4Method:'longlat',geographic:true,axisUnits:['grad','grad']}),/非度/);
 assert.match(browserUnsupportedReason({proj4Method:'longlat',geographic:true,axisUnits:['radian','radian']}),/非度/);
 assert.match(browserUnsupportedReason({supported:false,unsupportedReason:'requires grid'}),/requires grid/);
});
test('exact EPSG selection constructs browser CRS before persistence',()=>{
 const value={proj4Method:'utm',proj4:'+proj=utm +zone=48 +datum=WGS84 +units=m +no_defs',geographic:false};
 assert.equal(validateBrowserCrs(value),value);
 assert.throws(()=>validateBrowserCrs({...value,proj4:'+proj=unknown_projection'}),/无法解析/);
});
