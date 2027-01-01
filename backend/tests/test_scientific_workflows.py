"""Acceptance regressions using original-resolution data and independently read downloads."""
import json

import numpy as np
from fastapi.testclient import TestClient
from pyogrio import raw
from pyproj import CRS, Transformer
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from shapely.geometry import Polygon, shape

from app.cartography_engine.models import RasterMapInput
from app.cartography_engine.plates import Plate, produce
from app.data import describe_collection
from app.main import app
from app.preflight import preflight_task
from app.registry import dispatch, ToolError
from app.schemas import GeoContext
from app.workspace_models import LayerCreate, ProjectCreate, ProjectUpdate, ResourceRef, TaskCreate
from app.workspace_store import WorkspaceStore, TaskOutputStore, version
from test_cartography_engine import save_vector
from test_file_resources import envelope
from test_raster_grid import save, run
from test_workspace_api import dataset_layer, execute


def test_shp_mixed_repair_retains_all_features_attributes_ids_and_area(tmp_path, isolated_store):
    # Synthetic geometry. FIDs and total ring count match DATA-02; the
    # per-feature distribution is constructed, not observed in the source.
    fids=[212,214,220,223,226,230,237,241,244,248,249,250,251,253,254,258,259,264,267,269,270,271,278]
    path = tmp_path / 'parcels.shp'
    polygons = []
    for i in range(288):
        x, y = 380000 + 100*(i%20), 3000000 + 100*(i//20)
        ring = [(x,y), (x+50,y), (x+50,y+50)]
        count=45+int(i in fids[:7]) if i in fids else 0
        holes=[[(x+j,y+5),(x+j,y+20),(x+j,y+5)] for j in range(1,count+1)]
        polygons.append(Polygon([*ring,(x,y+50),(x,y)],holes))
    raw.write(path, geometry=np.array([p.wkb for p in polygons], dtype=object),
              fields=['parcel'], field_data=[np.arange(288,dtype=np.int32)],
              geometry_type='Polygon', driver='ESRI Shapefile', crs=CRS.from_epsg(32650).to_wkt())
    files = [envelope(p.name,p.read_bytes()) for p in tmp_path.glob('parcels.*')]
    payload = dict(filename='parcels.zip',components=files)
    with TestClient(app) as api:
        assert api.post('/v1/files/import',json=payload).status_code==422
        result=api.post('/v1/files/import',json={**payload,'repair_geometry':True})
        assert result.status_code==201, result.text[:500]
        desc,body=isolated_store.get_dataset(result.json()['resource']['id'])
    assert len(body['features'])==288
    for i,f in enumerate(body['features']):
        assert int(f['id'])==i and f['properties']=={'parcel':i}
        assert shape(f['geometry']).is_valid and shape(f['geometry']).area>0
    audit=desc.provenance['surface_repairs']
    assert [int(a['fid']) for a in audit]==fids
    assert sum(a['lines'] for a in audit)==1042
    assert all(a['area_delta']==0 and a['repaired_area']==2500 for a in audit)


@pytest.mark.parametrize('before,after',[(1677721,6),(2**40,2**41)])
def test_lossless_transition_download_and_class_map(isolated_store,before,after):
    src=np.full((4,4),before,dtype='uint64')
    dst=np.tile([after,after+1],(4,2))
    data={'before':save(isolated_store,src,dtype='float64'),'after':save(isolated_store,dst,dtype='float64')}
    rec=dispatch('raster.change_matrix',data,isolated_store,GeoContext())
    result=isolated_store.get_artifact(rec.artifact_id)[0]
    meta=result['metadata']
    assert meta['encoding']=='dense'
    with TestClient(app) as client:
        blob=client.get(result['download_url']).content
    with MemoryFile(blob) as buf, buf.open() as ds:
        codes=ds.read(1)
        assert json.loads(ds.tags()['GEOSPACE_CODEBOOK'])==meta['codebook']
        assert ds.tags()['GEOSPACE_AREA_METHOD']=='projected grid area'
    from app.format_conversion import export_raster, RasterExportRequest
    desc,blob=isolated_store.get_raster(result['raster']['id'])
    converted=export_raster(desc,blob,RasterExportRequest(format='cog'))
    with MemoryFile(converted.data) as memory, memory.open() as ds:
        np.testing.assert_array_equal(ds.read(1),codes)
        assert json.loads(ds.tags()['GEOSPACE_CODEBOOK'])==meta['codebook']
    assert len(np.unique(codes))==2
    for row in meta['report']['rows']:
        assert row['pixel_count']==8
        np.testing.assert_array_equal(codes==row['code'],(src==row['from_class'])&(dst==row['to_class']))
    record=dispatch('map.raster',dict(source={'kind':'artifact','id':rec.artifact_id}),isolated_store,GeoContext())
    display=isolated_store.get_artifact(record.artifact_id)[0]['metadata']['display']
    assert display['resampling']=='nearest'
    assert display['category_palette']=={str(row['code']):row['color'] for row in meta['codebook']}


@pytest.mark.parametrize('epsg',[3857,32650,6933,4326])
def test_area_basis_in_report_and_file(isolated_store,epsg):
    x,y=Transformer.from_crs(4326,epsg,always_xy=True).transform(117,60)
    step=.01 if epsg==4326 else 1000
    ref=save(isolated_store,np.tile([0,1],(10,5)),crs=f'EPSG:{epsg}',transform=from_origin(x,y,step,step))
    out,_,_,_=run(isolated_store,'otsu',dict(source=ref))
    m=out['metadata']
    if epsg!=4326:
        assert m['valid_area_km2']==pytest.approx(100)
        assert '投影网格' in m['area_label']
    else:
        assert '椭球' in m['area_label']
    assert m['area_label']==m['report']['metadata']['area_label']
    with MemoryFile(isolated_store.get_raster(out['raster']['id'])[1]) as buf,buf.open() as ds:
        assert ds.tags()['GEOSPACE_AREA_METHOD']==m['area_method']


@pytest.mark.parametrize('kind', ['raster','artifact'])
def test_otsu_mask_custom_plate_nearest_and_empty_warning(isolated_store,kind):
    src=save(isolated_store,np.tile([0,1],(8,4)))
    calc,_,valid,_=run(isolated_store,'calculator',dict(source=src,expression='B1 / 0'))
    assert not valid.any() and calc['metadata']['empty_result'] and 'NoData' in str(calc['warnings'])
    rec=dispatch('raster.otsu',dict(source=src),isolated_store,GeoContext())
    mask=isolated_store.get_artifact(rec.artifact_id)[0]
    raster=mask['raster']
    ref=(ResourceRef(kind='raster',id=raster['id'],version=raster['version']) if kind=='raster'
         else ResourceRef(kind='artifact',id=rec.artifact_id,version=version(mask)))
    repo=WorkspaceStore(isolated_store)
    p=repo.create_project(ProjectCreate(name='Mask'))
    p=repo.add_layer(p.id,LayerCreate(name='Otsu',resource=ref))
    proof=produce(repo,p.id,Plate(layers=[p.layers[0].id],theme='custom',dpi=120))
    assert proof['stats']['codes']==[0,1] and proof['stats']['resampling']=='nearest'
    assert '最近邻' in proof['methods'] and 'means' not in proof['stats']


def test_12_classes_and_named_point_line_overlays(isolated_store):
    ref,_,_=save_vector(isolated_store,values=list(range(12)))
    overlays=[]
    for kind,coords in [('Point',[114.12,22.304]),('LineString',[[114.1,22.3],[114.18,22.308]])]:
        data={'type':'FeatureCollection','features':[dict(type='Feature',geometry=dict(type=kind,coordinates=coords),properties={})]}
        desc=describe_collection(kind,data)
        isolated_store.save_dataset(desc,data)
        overlays.append(dict(kind='dataset',id=desc.id,label=kind,show_legend=kind=='Point'))
    record=dispatch('map.thematic',dict(source=ref,scheme='categorical',field='value',cmap='tab10',overlays=overlays),
                    isolated_store,GeoContext())
    meta=isolated_store.get_artifact(record.artifact_id)[0]['metadata']
    assert len(set(meta['class_colors']))==12
    assert [(o['geometry'],o['label'],o['legend']) for o in meta['overlays']]==[
        ('Point','Point',True),('LineString','LineString',False)]
    with pytest.raises(ValueError,match='颜色重复'):
        RasterMapInput(source={'kind':'raster','id':'r'},categorical=True,category_colors={'0':'#abcdef','1':'#ABCDEF'})


def test_frozen_plan_unpublished_chain_capacity_and_noop(isolated_store):
    repo=WorkspaceStore(isolated_store)
    pid=repo.create_project(ProjectCreate(name='Checkout')).id
    layer,_,_=dataset_layer(repo,pid)
    p=repo.get_project(pid)
    same=repo.update_project(pid,ProjectUpdate(revision=p.revision,view=p.view))
    assert same.revision==p.revision and same.updated_at==p.updated_at
    plan=preflight_task(repo,pid,tool_id='vector.buffer',raw_input={'source':{'layer':layer.name},'distance':50,'unit':'m'})
    assert plan['valid'] and plan['resolved_input']['source']==layer.resource.model_dump()
    frozen=TaskCreate(tool_id='vector.buffer',input=plan['resolved_input'],publish_layer=False,
                      preflight_token=plan['preflight_token'],request_key='one')
    with pytest.raises(ToolError,match='预检'):
        repo.create_task(pid,frozen.model_copy(update={'input':{**frozen.input,'distance':60}}))
    with pytest.raises(ToolError,match='version changed'):
        repo.create_task(pid,frozen.model_copy(update={'input':{**frozen.input,'source':{**frozen.input['source'],'version':'stale'}}}))

    def process(request):
        queued=repo.create_task(pid,request)
        assert queued.input_versions
        with pytest.raises(ToolError,match='tool version'):
            repo.validate_frozen_task(queued.model_copy(update={'tool_version':'old'}))
        running,token=repo.claim_task()
        execute(running,TaskOutputStore(repo,pid,running.id,token))
        return repo.get_task(pid,running.id)
    first=process(frozen)
    assert first.status=='succeeded' and first.output_resource.version and not first.output_layer_id
    # Capacity is reached after calculation was requested. Keep the artifact regardless.
    with isolated_store._connect() as conn:
        project=repo._project(conn,pid)
        project.layers.extend(layer.model_copy(update={'id':f'l{i}'}) for i in range(99))
        repo._save_project(conn,project)
    second=process(TaskCreate(tool_id='vector.centroid',input={'source':first.output_resource.model_dump()},request_key='two'))
    assert second.status=='succeeded' and second.output_resource.id==second.artifact_id
    assert '100' in second.publication_error and not second.output_layer_id
    assert isolated_store.get_artifact(second.artifact_id)[0]['features']
    assert repo.list_tasks(pid,1,1)[0].id==first.id
