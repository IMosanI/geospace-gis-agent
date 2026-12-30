from fastapi.testclient import TestClient
from app.main import app


def test_journal_and_lock():
    with TestClient(app) as c:
        p=c.post('/v1/projects',json={'name':'Map'}).json()
        base='/v1/projects/'+p['id']
        d=c.post('/v1/datasets',json=dict(name='points',geojson=dict(type='FeatureCollection',features=[
            dict(type='Feature',geometry=dict(type='Point',coordinates=[110,33]),properties={})]))).json()
        p=c.post(base+'/layers',json=dict(name='P',resource=dict(kind='dataset',id=d['id'],version=d['version']))).json()
        lid=p['layers'][0]['id']
        def run(action,**kwargs):
            nonlocal p
            r=c.post(base+'/map-command',json=dict(action=action,revision=p['revision'],origin='agent',**kwargs))
            assert r.is_success,r.text
            p=r.json()
        run('snapshot',name='A')
        run('layer',layer_id=lid,visible=False,favorite=True,scale=[0,90000])
        step=p['revision']
        assert c.post(base+'/map-command',json=dict(action='undo',revision=1)).status_code==409
        run('undo')
        assert p['layers'][0]['visible']
        run('redo')
        assert not p['layers'][0]['visible']
        run('restore',name='A')
        assert p['layers'][0]['visible']
        run('replay',step=step)
        assert not p['layers'][0]['visible']
        run('bookmark',name='B')
        run('camera',view=dict(mode='3d',pitch=60))
        run('restore',name='B')
        assert p['view']['mode']=='2d'
        run('group',name='调查/道路',members=[lid])
        assert [g['name'] for g in p['workspace']['groups']]==['调查','调查/道路']
        run('layer',layer_id=lid,style=dict(opacity=.4))
        assert p['workspace']['panes'][0]['layers'][0]['style_override']['opacity']==.4
        run('layer',layer_id=lid,locked=True)
        assert c.delete(base+'/layers/'+lid,params=dict(revision=p['revision'])).status_code==409
        state=c.get(base+'/map-state').json()
        assert state['history'][-1]['origin']=='agent'
        assert state['flags'][lid]['locked']


def test_xyz_matches_across_tile_boundaries():
    from app.imagery_tiles import render
    from app.raster_core import describe
    from app.workspace_models import RasterDisplay
    from test_terrain_tiles import dem
    from PIL import Image
    from io import BytesIO
    import numpy as np
    source=dem()
    desc=describe(source,'tile')
    def tile(x):
        return np.asarray(Image.open(BytesIO(render(source,desc,RasterDisplay(palette='terrain'),'test',(3,x,2)))))
    left,right=tile(2),tile(3)
    assert left.shape==(256,256,4)
    assert np.array_equal(left[:,-1],right[:,0])
    assert left[0,0,3]==255 and not tile(0)[:,:,3].any()
