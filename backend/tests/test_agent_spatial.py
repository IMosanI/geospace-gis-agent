import base64
import hashlib
import io
import json
import zipfile

import numpy as np
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds

from app.agent_spatial import Study, compare
from app.data import describe_collection
from app.raster_core import describe
from app.registry import ToolError
from app.workspace_models import ProjectCreate, LayerCreate, ResourceRef
from app.workspace_store import WorkspaceStore


@pytest.fixture
def scene(isolated_store):
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name="Study"))
    ids = []

    def add(d, kind):
        p = repo.add_layer(project.id, LayerCreate(name=d.name, resource=ResourceRef(kind=kind, id=d.id, version=d.version)))
        ids.append(next(l.id for l in p.layers if l.resource.id == d.id))

    for i in range(2):
        z = np.full((20, 30), 1, dtype='float32')
        z[:4] = -9999
        z[8:, :12] = 1 + i
        with MemoryFile() as mem:
            with mem.open(driver='GTiff', width=30, height=20, count=1, dtype='float32', crs='EPSG:4326',
                          transform=from_bounds(115, 29, 116, 30, 30, 20), nodata=-9999) as ds:
                ds.write(z, 1)
            blob = mem.read()
        d = describe(blob, 'Raster '+str(i))
        repo.store.save_raster(d, blob)
        add(d, 'raster')
    for i in range(2):
        vertices = [[115, 29], [115.5+i*.3, 29], [115.5+i*.3, 30], [115, 30], [115, 29]]
        data = dict(type='FeatureCollection', features=[dict(type='Feature', properties={'name':'Area'},
                    geometry=dict(type='Polygon', coordinates=[vertices]))])
        d = describe_collection('Area '+str(i), data)
        repo.store.save_dataset(d, data)
        add(d, 'dataset')
    return repo, project.id, ids


def test_preflight_and_same_grid(scene):
    repo, pid, ids = scene
    def run(**params):
        return compare(repo, pid, Study(action='compare', layers=ids[:2], **params))
    result = run()
    assert result['metrics']['excluded'] > 0
    assert result['metrics']['changed_pct'] == pytest.approx(30, abs=1)
    assert run(tolerance=1)['metrics']['changed'] == 0
    assert run(boundary=ids[2], feature=0)['metrics']['changed_pct'] > 50
    assert run(polygon=[[115.6,29],[116,29],[116,30],[115.6,30]])['metrics']['changed'] == 0
    with pytest.raises(ToolError, match='版本'):
        run(versions={ids[0]:'old'})
    with pytest.raises(ToolError, match='波段'):
        run(bands=(1,2))
    with pytest.raises(ToolError, match='时间'):
        run(dates=('2025-02-01','2024-01-01'))
    with pytest.raises(ToolError, match='不属于'):
        compare(repo,pid,Study(layers=['other']))


def test_research_archive_roundtrip(scene):
    repo,pid,ids=scene
    reply=compare(repo,pid,Study(layers=ids[:2],mode='classes',action='bundle',include_project=True))
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(reply['zip']))) as package:
        assert zipfile.is_zipfile(io.BytesIO(package.read('project.geospace.zip')))
        for line in package.read('SHA256SUMS').decode().splitlines():
            h,path=line.split()
            assert hashlib.sha256(package.read(path)).hexdigest()==h
        saved=json.loads(package.read('study.json'))
        replay=compare(repo,pid,Study(action='compare',versions=saved['versions'],**saved['parameters']))
        assert replay['metrics']==saved['metrics']
        assert len(replay['transitions'])==2
        with MemoryFile(package.read('comparison.tif')) as source, source.open() as ds:
            assert ds.crs.to_epsg()==6933
            assert np.nansum(ds.read(3))==saved['metrics']['changed']


def test_vector_coverage(scene):
    repo,pid,ids=scene
    result=compare(repo,pid,Study(layers=ids[2:],mode='coverage',action='compare'))
    assert result['metrics']['increased'] > 0 and result['metrics']['decreased'] == 0


def test_native_archive(scene):
    repo,pid,ids=scene
    req=Study(action='compare',layers=ids[:2],resolution='native')
    result=compare(repo,pid,req)
    assert result['metrics']==dict(valid=480, excluded=120, changed=144, changed_pct=30, increased=144,
                                   decreased=0, mean_delta=0.3)
    stream=io.BytesIO()
    compare(repo,pid,req.model_copy(update=dict(action='bundle',versions=result['versions'])),stream)
    with zipfile.ZipFile(stream) as z, MemoryFile(z.read('comparison.tif')) as tif, tif.open() as ds:
        assert ds.shape==(20,30) and ds.crs.to_epsg()==4326
        assert np.nansum(ds.read(3))==144
        assert np.isnan(ds.read(3)[:4]).all()
    classes=compare(repo,pid,req.model_copy(update=dict(mode='classes',boundary=ids[2],feature=0)))
    assert sum(row[2] for row in classes['transitions'])==240
    assert classes['metrics']['changed']==144


def test_native_requires_matching_transform(scene):
    repo,pid,ids=scene
    with MemoryFile() as mem:
        with mem.open(driver='GTiff',width=30,height=20,count=1,dtype='float32',crs='EPSG:4326',
                      transform=from_bounds(115.01,29,116.01,30,30,20)) as ds:
            ds.write(np.ones((20,30),dtype='float32'),1)
        blob=mem.read()
    d=describe(blob,'Offset')
    repo.store.save_raster(d,blob)
    project=repo.add_layer(pid,LayerCreate(name=d.name,resource=ResourceRef(kind='raster',id=d.id,version=d.version)))
    layer=next(l.id for l in project.layers if l.resource.id==d.id)
    with pytest.raises(ToolError,match='对齐'):
        compare(repo,pid,Study(action='compare',resolution='native',layers=[ids[0],layer]))


@pytest.mark.parametrize('kind',['series','change','rank','matrix','flow'])
def test_project_publication(scene,kind):
    from app.cartography_engine.plates import Plate,produce
    repo,pid,ids=scene
    p=Plate(layers=ids[:2],labels=['A','B'],kind=kind,breaks=[1.5],zones=ids[2],dpi=120)
    result=produce(repo,pid,p)
    assert base64.b64decode(result['image']).startswith(b'\x89PNG')
    assert result['stats']['valid']==480
    if kind=='matrix':
        assert result['stats']['matrix']==[[336,144],[0,0]]
    if kind=='flow':
        assert result['stats']['adjacent_counts']==[[[336,144],[0,0]]]
    assert len(result['recipe']['versions'])==3
    if kind=='series':
        with pytest.raises(ToolError,match='重叠'):
            produce(repo,pid,p.model_copy(update={'boxes':{'north':(5,5,15,15)}}))
        with pytest.raises(ToolError,match='版本'):
            produce(repo,pid,p.model_copy(update={'versions':{ids[0]:'old'}}))
