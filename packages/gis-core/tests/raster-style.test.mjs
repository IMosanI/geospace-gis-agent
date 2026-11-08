import test from "node:test";
import assert from "node:assert/strict";
import {rasterBands,rasterDisplayDefaults,rasterDisplayError,rasterManualRange} from "../src/workbench/rasterStyle.mjs";
test("single-band defaults and UI options match actual source bands and calibrated units",()=>{
 const descriptor={count:1,bands:[{index:1,name:"DEM",unit:"m",minimum:12,maximum:44}]};
 const defaults=rasterDisplayDefaults(descriptor);
 assert.equal(defaults.mode,"single");assert.equal(defaults.green,1);assert.equal(defaults.blue,1);
 assert.deepEqual(rasterBands(descriptor).map(band=>band.label),["1 · DEM (m)"]);
 assert.throws(()=>rasterDisplayDefaults(descriptor,"rgb"),/三个波段/);
 assert.deepEqual(rasterManualRange(descriptor,defaults),{minimum:12,maximum:44});
 assert.equal(rasterDisplayError(null,descriptor),"");
 assert.match(rasterDisplayError({...defaults,band:2},descriptor),/波段数/);
});
test("RGB supports arbitrary legal source combinations and guards source count, gamma and manual limits",()=>{
 const descriptor={count:4,bands:[]};
 const value={...rasterDisplayDefaults(descriptor,"rgb"),red:4,green:3,blue:2};
 assert.equal(rasterDisplayError(value,descriptor),"");
 assert.equal(rasterBands(descriptor).length,4);
 assert.match(rasterDisplayError({...value,blue:5},descriptor),/波段数/);
 assert.match(rasterDisplayError({...value,gamma:NaN},descriptor),/Gamma/);
 assert.match(rasterDisplayError({...value,stretch:"manual",minimum:3,maximum:2},descriptor),/下限/);
 assert.match(rasterDisplayError({...value,stretch:"manual",minimum:"3 m",maximum:4},descriptor),/下限/);
 assert.equal(rasterDisplayError({...value,stretch:"manual",minimum:3,maximum:4},descriptor),"");
});
