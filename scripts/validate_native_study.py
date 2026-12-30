"""PYTHONPATH=backend python scripts/validate_native_study.py INPUT_DIR OUTPUT_DIR [--stress]."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace
from uuid import uuid4
from zipfile import ZipFile

import numpy as np
import rasterio
from rasterio.features import geometry_mask
from rasterio.windows import Window

from app.agent_spatial import Study, compare
from app.large_rasters import describe_path
from app.project_packages import import_package
from app.store import Store
from app.workspace_models import LayerCreate, ProjectCreate, ResourceRef
from app.workspace_store import WorkspaceStore


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def stress():
    with TemporaryDirectory() as directory:
        repo = WorkspaceStore(Store(Path(directory)/'stress.db'))
        pid = repo.create_project(ProjectCreate(name='Stress')).id
        h, w = 8193, 8195
        ids = []
        expected = 0
        for i in range(2):
            token = uuid4().hex
            path = Path(directory)/'uploads'/(token+'.part')
            path.parent.mkdir(exist_ok=True)
            with rasterio.open(path, 'w', driver='GTiff', width=w, height=h, count=1, dtype='int16',
                               tiled=True, compress='deflate', crs='EPSG:4326',
                               transform=rasterio.transform.from_bounds(113,24,116,27,w,h)) as ds:
                for y in range(0,h,256):
                    rows = min(h-y,256)
                    z = (np.arange(y,y+rows)[:,None]+np.arange(w)) % 37
                    if i:
                        expected += int((z == 0).sum())
                        z[z == 0] = 1
                    ds.write(z.astype('int16'),1,window=Window(0,y,w,rows))
            req = SimpleNamespace(name=str(i),source_crs=None,override_source_crs=False)
            d = describe_path(path, str(i)+'.tif',req,sha(path))
            repo.store.save_managed_raster(d,path,token,'{}')
            p = repo.add_layer(pid, LayerCreate(name=d.name,resource=ResourceRef(kind='raster',id=d.id,version=d.version)))
            ids.append(next(l.id for l in p.layers if l.resource.id==d.id))
        start = perf_counter()
        report = compare(repo,pid,Study(action='compare',resolution='native',layers=ids))
        seconds = perf_counter()-start
        m = report['metrics']
        assert m['valid']==h*w and m['changed']==expected and m['increased']==expected
        return dict(width=w,height=h,seconds=seconds,blocks=report['grid']['blocks'],expected=expected,**m)


def verify(folder, output):
    (output/'gis-data').mkdir(parents=True,exist_ok=True)
    repo = WorkspaceStore(Store(output/'gis-data/geospace.sqlite3'))
    package = folder/'Ganzhou.geospace.zip'
    with package.open('rb') as f:
        p = import_package(repo,f,sha(package),'native-'+sha(package)[:16])['project']
    pid = p['id']
    (output/'pid').write_text(pid)
    layers = {l['name']:l['id'] for l in p['layers']}
    county = next(v for k,v in layers.items() if '县区' in k)
    inputs = [package,folder/'county.geojson']
    arrays = {}
    for name in ['2001','2011','2021','delta']:
        path = folder/(name+'.tif')
        inputs.append(path)
        with rasterio.open(path) as src:
            arrays[name] = src.read(1,masked=True).astype('float64')
            transform = src.transform
    results = {'sha256':{f.name:sha(f) for f in inputs}, 'intervals':{}}
    for a,b in [('2001','2011'),('2011','2021'),('2001','2021')]:
        req = Study(action='compare',resolution='native',layers=[layers['RSEI_'+n] for n in (a,b)])
        ref = arrays[b]-arrays[a]
        native = compare(repo,pid,req)
        preview = compare(repo,pid,req.model_copy(update={'resolution':'preview'}))
        metrics = native['metrics']
        assert metrics['valid']==ref.count() and metrics['increased']==int((ref>0).sum())
        assert metrics['decreased']==int((ref<0).sum()) and abs(metrics['mean_delta']-ref.mean())<1e-12
        results['intervals'][a+'-'+b] = dict(native=metrics,preview=preview['metrics'],mean_reference=float(ref.mean()))
    with (output/'native.zip').open('w+b') as out:
        compare(repo,pid,req.model_copy(update={'action':'bundle','versions':native['versions']}),out)
    with ZipFile(output/'native.zip') as z:
        with rasterio.io.MemoryFile(z.read('comparison.tif')) as mem, mem.open() as ds:
            assert ds.transform==transform
            diff = ds.read(2,masked=True)-ds.read(1,masked=True)
            assert np.array_equal(diff.mask,arrays['delta'].mask)
            err = (diff-arrays['delta']).compressed()
            results.update(max_abs_error=float(abs(err).max()),rmse=float(np.sqrt(np.mean(err**2))))
            assert abs(err).max()<1e-7
    rows = []
    for i,f in enumerate(json.loads((folder/'county.geojson').read_text())['features']):
        mask = geometry_mask([f['geometry']],ref.shape,transform,invert=True)
        expected = ref[mask]
        m = compare(repo,pid,req.model_copy(update={'boundary':county,'feature':i}))['metrics']
        rows.append([f['properties']['name'],m['valid'],m['mean_delta'],float(expected.mean())])
        assert m['valid']==expected.count() and abs(m['mean_delta']-expected.mean())<1e-12
    assert len(rows)==18
    results['counties_checked'] = len(rows)
    with (output/'counties.csv').open('w',encoding='utf-8-sig',newline='') as f:
        csv.writer(f,lineterminator='\n').writerows([['县区','有效像元','平均变化','独立对照'],*rows])
    return results


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--stress',action='store_true')
    args = parser.parse_args()
    result = verify(args.folder,args.output)
    if args.stress:
        result['synthetic_stress'] = stress()
    (args.output/'metrics.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))
