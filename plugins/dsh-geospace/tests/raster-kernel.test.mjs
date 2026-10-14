import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync,existsSync,mkdtempSync,writeFileSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {spawnSync} from 'node:child_process';
import {executeRaster} from '../src/processing/raster.mjs';
import {encodeRasterTiff} from '../src/processing/raster-tiff.mjs';
const cases=JSON.parse(readFileSync(new URL('./fixtures/browser-raster-golden.json',import.meta.url))).cases;
function equalMetadata(actual,expected){
 assert.deepEqual(Object.keys(actual).sort(),Object.keys(expected).sort());
 for(const [k,v] of Object.entries(expected))if(typeof v==='number')assert.ok(Math.abs(actual[k]-v)<1e-12,k);else assert.deepEqual(actual[k],v,k);
}
for(const c of cases)test('browser kernel matches actual Python scientific handler: '+c.name,()=>{
 const r=executeRaster(c.snapshot);
 assert.deepEqual([...r.values].map(v=>Number.isNaN(v)?null:v),c.expected.values);
 assert.deepEqual(r.grid,c.expected.grid);equalMetadata(r.metadata,c.expected.metadata);
 assert.equal(r.statistics.valid_count,c.expected.values.filter(v=>v!==null).length);
});
test('all twelve browser GeoTIFF outputs are independently decoded by Rasterio',()=>{
 const dir=mkdtempSync(join(tmpdir(),'gis-goldens-')),venv=fileURLToPath(new URL('../../../.venv/bin/python',import.meta.url));
 try{
  const expectations=cases.map(c=>{writeFileSync(join(dir,c.name+'.tif'),encodeRasterTiff(executeRaster(c.snapshot)));return {name:c.name,...c.expected};});
  writeFileSync(join(dir,'expected.json'),JSON.stringify(expectations));
  const check=spawnSync(existsSync(venv)?venv:'python3',['-c',[
   'import sys,json,math,pathlib,numpy as np,rasterio',
   'root=pathlib.Path(sys.argv[1])',
   'for c in json.loads((root/"expected.json").read_text()):',
   ' with rasterio.open(root/(c["name"]+".tif")) as ds:',
   '  a=ds.read(1).reshape(-1); mask=ds.read_masks(1).reshape(-1)',
   '  assert [None if np.isnan(v) else float(v) for v in a] == c["values"]',
   '  assert [bool(v) for v in mask] == [v is not None for v in c["values"]]',
   '  assert ds.crs.to_epsg() == c["grid"]["epsg"]',
   '  assert list(ds.transform)[:6] == c["grid"]["transform"]',
   '  assert ds.units == (c["metadata"].get("output_unit"),)',
   '  assert ds.scales == (1.0,) and ds.offsets == (0.0,) and math.isnan(ds.nodata)',
  ].join('\n'),dir],{encoding:'utf8'});assert.equal(check.status,0,check.stderr||check.error?.message);
 }finally{rmSync(dir,{recursive:true,force:true});}
});
test('rejects corrupted snapshots, stale references, unsupported grids and unsafe parameter assumptions',()=>{
 for(const mutate of [s=>s.tool_version='stale',s=>s.engine_version='stale',s=>s.grid.width=262145,s=>s.grid.transform[1]=1,s=>s.grid.projected='yes',s=>s.input.band_b=1,s=>s.bands.pop(),s=>s.bands[0].values_base64='!',s=>s.bands[0].valid_base64=btoa(String.fromCharCode(2,1,1,1,1,1)),s=>s.source.resource.id='changed',s=>s.input.output_path='/tmp/unsafe',s=>s.semantics.calibration.a_scale=Infinity]){
  const s=structuredClone(cases[0].snapshot);mutate(s);assert.throws(()=>executeRaster(s));
 }
 const s=structuredClone(cases.find(c=>c.name==='velocity_m_away').snapshot);s.input.unit='m';assert.throws(()=>executeRaster(s));
 s.input.unit='m/year';s.input.reference='';assert.throws(()=>executeRaster(s));
});
test('rejects finite Float64 results that overflow Float32 rather than silently writing infinity',()=>{
 const s=structuredClone(cases.find(c=>c.name==='velocity_m_away').snapshot),v=new Float64Array(6).fill(1e40);s.bands[0].values_base64=Buffer.from(v.buffer).toString('base64');s.bands[0].valid_base64=Buffer.from([1,1,1,1,1,1]).toString('base64');assert.throws(()=>executeRaster(s),/Float32/);
});
