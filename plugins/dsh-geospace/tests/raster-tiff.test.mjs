import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, writeFileSync, rmSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';
import { encodeRasterTiff } from '../src/processing/raster-tiff.mjs';

const venv = fileURLToPath(new URL('../../../.venv/bin/python', import.meta.url));
const python = existsSync(venv) ? venv : 'python3';
const makeResult = (epsg = 4326, unit = 'mm') => ({
  width: 2, height: 2, grid: { crs: 'EPSG:' + epsg, epsg, projected: epsg !== 4326,
    transform: epsg === 4326 ? [0.1, 0, 113.25, 0, -0.2, 23.5] : [30, 0, 420123, 0, -30, 2600123] },
  values: new Float32Array([1.25, NaN, -2.5, 9]), metadata: { output_unit: unit },
});
test('encoded bytes round trip through real Rasterio with CRS, affine, Float32, NaN and units', () => {
  const dir = mkdtempSync(join(tmpdir(), 'geospace-tiff-'));
  try {
    const cases = [makeResult(), makeResult(3857, 'mm/year'), makeResult(32650)];
    const allNaN = makeResult(); allNaN.values.fill(NaN); cases.push(allNaN);
    const noUnit = makeResult(); noUnit.metadata = { index: 'NDVI' }; cases.push(noUnit);
    const max = makeResult(); max.width = max.height = 512; max.values = new Float32Array(262144).fill(NaN); cases.push(max);
    for (const [i, result] of cases.entries()) {
      const bytes = encodeRasterTiff(result);
      assert.ok(bytes instanceof Uint8Array && bytes.length < 2 * 1024 * 1024);
      const directory = new DataView(bytes.buffer), le = directory.getUint16(0) === 0x4949, ifd = directory.getUint32(4, le);
      const tags = Array.from({length:directory.getUint16(ifd,le)},(_,i)=>directory.getUint16(ifd+2+i*12,le));
      assert.equal(tags.includes(338),false);
      assert.equal(directory.getUint32(ifd+2+tags.length*12,le),0);
      const path = join(dir, i + '.tif'); writeFileSync(path, bytes);
      const check = spawnSync(python, ['-c', [
        'import sys,json,math,numpy as np,rasterio',
        'expected=json.loads(sys.argv[2])',
        'with rasterio.open(sys.argv[1]) as ds:',
        ' assert ds.count == 1 and ds.width == expected["width"] and ds.height == expected["height"]',
        ' assert ds.crs.to_epsg() == expected["epsg"]',
        ' assert list(ds.transform)[:6] == expected["transform"]',
        ' assert ds.dtypes == ("float32",) and math.isnan(ds.nodata)',
        ' assert ds.scales == (1.0,) and ds.offsets == (0.0,)',
        ' assert ds.units == (expected["unit"],)',
        ' arr=ds.read(1); mask=ds.read_masks(1)',
        ' if expected["allNaN"]: assert np.isnan(arr).all() and (mask == 0).all()',
        ' else: assert arr[0,0] == 1.25 and np.isnan(arr[0,1]) and arr[1,0] == -2.5 and arr[1,1] == 9 and mask.tolist() == [[255,0],[255,255]]',
        ' assert ds.tags()["TIFFTAG_IMAGEDESCRIPTION"] == "GeoSpace raster processing"',
      ].join('\n'), path, JSON.stringify({ width: result.width, height: result.height,
        epsg: result.grid.epsg, transform: result.grid.transform, unit: result.metadata.output_unit ?? null,
        allNaN: result.values.every(Number.isNaN) })], { encoding: 'utf8' });
      assert.equal(check.status, 0, check.stderr || check.error?.message);
    }
  } finally { rmSync(dir, { recursive: true, force: true }); }
});
test('rejects malformed dimensions, values, CRS, affine and unsupported unit', () => {
  for (const mutate of [
    r => { r.width = 0; }, r => { r.height = 1.5; }, r => { r.width = 262145; },
    r => { r.values = [1, 2, 3, 4]; }, r => { r.values = new Float32Array(3); },
    r => { r.values[0] = Infinity; }, r => { r.grid.epsg = 65536; },
    r => { r.grid.crs = 'EPSG:3857'; }, r => { r.grid.projected = 'false'; },
    r => { r.grid.transform[1] = 1; }, r => { r.grid.transform[3] = 1; },
    r => { r.grid.transform[0] = -1; }, r => { r.grid.transform[4] = 1; },
    r => { r.grid.transform[2] = NaN; }, r => { r.grid.transform = [1, 0, 0]; },
    r => { r.metadata.output_unit = '<unsafe>'; },
  ]) { const result = makeResult(); mutate(result); assert.throws(() => encodeRasterTiff(result)); }
});
test('arbitrary output paths, URLs and TIFF metadata cannot affect output', () => {
  const result = makeResult(); const baseline = encodeRasterTiff(result);
  result.path = '/tmp/unsafe'; result.url = 'https://invalid.example'; result.metadata.Artist = 'unsafe';
  result.metadata.ModelPixelScale = [99, 99, 0];
  assert.deepEqual(encodeRasterTiff(result), baseline);
});
