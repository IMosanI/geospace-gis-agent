import io
from xml.etree import ElementTree
from fastapi.testclient import TestClient
from PIL import Image
import pytest
from app.main import app
from app.cartography_engine.studio import histogram_edges
import numpy as np

panel = dict(kind='bars', names=['Water'], series=[[3, None, 12, -2]], labels=['A','B','C','D'])

@pytest.mark.parametrize('fmt', ['pdf','svg','tiff','png'])
def test_print_assets(fmt):
    response=TestClient(app).post('/v1/figures',json=dict(panels=[panel],width=85,height=90,fmt=fmt))
    assert response.status_code==200, response.text[:100]
    if fmt=='svg':
        assert ElementTree.fromstring(response.content).tag.endswith('svg')
    elif fmt=='pdf':
        assert response.content.startswith(b'%PDF')
    else:
        with Image.open(io.BytesIO(response.content)) as image:
            assert image.format.lower()==fmt and abs(image.width-85/25.4*300)<1.1
            assert abs(image.info['dpi'][0]-300)<1

@pytest.mark.parametrize('kind',['histogram','line','stacked','grouped','correlation','matrix','scatter','box','violin'])
def test_charts(kind):
    p=dict(kind=kind,x=[1,2,3,4],series=[[2,3,4,8],[1,3,4,5]],names=['A','B'])
    r=TestClient(app).post('/v1/figures',json=dict(panels=[p],dpi=120))
    assert r.status_code==200, r.text[:100]

def test_histogram_counts_and_edges():
    values=np.array([0]*6+[6.82,7.76,11.74,22.74,28.24,33.4])
    assert np.histogram(values,histogram_edges(values,0))[0].tolist()==[8,1,2,1]

@pytest.mark.parametrize('patch',[
    dict(width=300,height=300,dpi=600),dict(panels=[panel]*7),
    dict(panels=[dict(panel,x=[1])]),dict(panels=[dict(panel,error=[1,2,-3,4])]),
    dict(panels=[dict(kind='map',asset='../bad')]),dict(panels=[dict(panel,kind='stacked')]),
    dict(panels=[dict(panel,kind='scatter',x=[1,1,1,1])])])
def test_reject_bad_specs(patch):
    assert TestClient(app).post('/v1/figures',json={'panels':[panel],**patch}).status_code==422


def test_detector_and_seasonal():
    from app.cartography_engine.studio import detector,decomposition
    y=np.tile(np.array([0.,1.,3.,5.]),6)
    a=np.tile([0,0,1,1],6)
    b=np.tile([0,1,0,1],6)
    q,n=detector(np.array([y,a,b]))
    assert n==24 and q[0,1]==q[1,0]==1 and 0<q[0,0]<1
    trend,season,residual=decomposition(y,4)
    np.testing.assert_allclose(trend[2:-2]+season[2:-2]+residual[2:-2],y[2:-2])
    for kind in ['detector','seasonal','shap']:
        spec=dict(kind=kind,period=4,names=['Index'],series=[y.tolist()])
        if kind!='seasonal':
            spec.update(names=['Index','A','B'],series=[y.tolist(),a.tolist(),b.tolist()])
        response=TestClient(app).post('/v1/figures',json=dict(panels=[spec],dpi=120))
        assert response.status_code==200,response.text[:180]
    with pytest.raises(ValueError):
        decomposition(y[:3],4)
