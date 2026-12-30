import numpy as np
import pytest
from app.scene_analysis import sight,visibility,Analysis
from app.scene_cache import build
from app.large_rasters import ManagedRasterFile
from app.registry import ToolError
from app.workspace_models import ProjectCreate
from app.workspace_store import WorkspaceStore
from app.map_commands import plan,MapPlan,load


def test_ridge_and_missing_terrain():
    z=np.zeros((7,7))
    z[:,3]=12
    clear,known=visibility(z,3,0,1.7,0)
    assert clear[3,2] and not clear[3,6] and known.all()
    z[:,3]=np.nan
    clear,known=visibility(z,3,0,1.7,0)
    assert not known[3,6] and not clear[3,6]
    req=Analysis(mode='sight',observer=2,target=2)
    line=dict(elevations=[0,10,0],points=[[0,0],[1,0],[2,0]],horizontal=100)
    assert sight(line,req)['clearance']==-8
    assert not sight(line,req)['visible']


def test_plan_is_atomic_and_reversible(isolated_store):
    repo=WorkspaceStore(isolated_store)
    p=repo.create_project(ProjectCreate(name='Atomic'))
    steps=[dict(action='camera',view=dict(mode='3d',pitch=55))]
    preview=plan(repo,p.id,MapPlan(steps=steps,revision=1))
    assert preview['before']['view']['mode']=='2d' and preview['view']['pitch']==55 and repo.get_project(p.id).view.pitch==0
    with pytest.raises(ToolError):
        plan(repo,p.id,MapPlan(steps=steps+[dict(action='layer',layer_id='missing')],revision=1,mode='apply'))
    assert repo.get_project(p.id).revision==1
    plan(repo,p.id,MapPlan(steps=steps,revision=1,mode='apply'))
    assert repo.get_project(p.id).revision==2
    with pytest.raises(ToolError):
        plan(repo,p.id,MapPlan(steps=steps,revision=1,mode='apply'))
    with repo.store._connect() as c:
        assert len(load(c,p.id)['past'])==1


def test_local_pyramid_preserves_source(tmp_path):
    import rasterio
    from rasterio.transform import from_bounds
    src=tmp_path/'input.tif'
    dst=tmp_path/'cache.tif'
    data=np.arange(768*768,dtype='int16').reshape(768,768)
    with rasterio.open(src,'w',driver='GTiff',width=768,height=768,count=1,dtype='int16',
                       transform=from_bounds(0,0,1,1,768,768),crs='EPSG:4326') as ds:
        ds.write(data,1)
    raw=src.read_bytes()
    assert build(ManagedRasterFile(src,len(raw),'EPSG:4326'),dst)
    assert src.read_bytes()==raw
    with rasterio.open(dst) as ds:
        assert ds.overviews(1) and ds.tags(ns='IMAGE_STRUCTURE')['LAYOUT']=='COG'
        np.testing.assert_array_equal(data,ds.read(1))


def test_flood_comparison_counts_cells_after_connectivity(tmp_path):
    from types import SimpleNamespace as Obj
    from rasterio.transform import from_bounds
    import rasterio
    from app.scene_analysis import analyze

    src = tmp_path / 'valley.tif'
    bounds = (0, 0, .05, .05)
    z = np.full((5, 5), 20, dtype='int16')
    z[2, :4] = [1, 1, 2, 3]
    z[0, 4] = 1  # isolated low cell
    with rasterio.open(src, 'w', driver='GTiff', width=5, height=5, count=1, dtype='int16',
                       transform=from_bounds(*bounds, 5, 5), crs='EPSG:4326') as ds:
        ds.write(z, 1)
    handle = ManagedRasterFile(src, src.stat().st_size, 'EPSG:4326')
    layer = Obj(id='dem', resource=Obj(version='v1'))
    desc = Obj(bounds=bounds, width=5, height=5)
    repo = Obj(get_project=lambda _: Obj(layers=[layer]),
               resource_info=lambda *a, **kw: dict(kind='raster', descriptor=dict(id='x')),
               store=Obj(get_raster=lambda _: (desc, handle)))
    def run(**kw):
        return analyze(repo, 'p', 'dem', Analysis(mode='flood', level=4, baseline=2, **kw))

    assert run()['valid_cells'] == 25
    result = run(start=(.005, .025), region=(.4, 0, 1, 1))
    assert result['baseline_m2'] == 0
    assert result['flooded_m2'] == result['added_m2'] == 2 * result['cell_m2']
    with pytest.raises(ToolError, match='版本'):
        run(resource_version='v2')
    with pytest.raises(ToolError, match='选区'):
        run(region=(0, 0, 0, 0))
