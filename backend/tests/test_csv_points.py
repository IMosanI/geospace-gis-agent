import base64
import pytest
from fastapi.testclient import TestClient
from pyproj import Transformer
from app.main import app


def envelope(text, **options):
    blob = text if isinstance(text, bytes) else text.encode('utf-8-sig')
    return {'filename': 'points.csv', 'content_base64': base64.b64encode(blob).decode(), **options}


def test_inspect_prefers_wgs84_columns_and_import_requires_explicit_crs(isolated_store):
    body=envelope('id,name,marlon,marlat,wgs84lon,wgs84lat\n001,"学校, A",115,26,114.9,25.8\n')
    with TestClient(app) as api:
        preview=api.post('/v1/files/inspect',json=body).json()
        assert preview['kind']=='csv' and preview['row_count']==1
        assert preview['suggested_x']=='wgs84lon' and preview['suggested_y']=='wgs84lat'
        assert preview['preview'][0][1]=='学校, A'
        params={**body,'csv':{'x_field':'wgs84lon','y_field':'wgs84lat'}}
        assert api.post('/v1/files/import',json=params).status_code==422
        response=api.post('/v1/files/import',json={**params,'source_crs':'EPSG:4326'})
    assert response.status_code==201,response.text
    result=response.json();desc,collection=isolated_store.get_dataset(result['resource']['id'])
    f=collection['features'][0]
    assert f['properties']['id']=='001' and f['properties']['name']=='学校, A'
    assert f['geometry']['coordinates']==[114.9,25.8]
    assert desc.provenance['source_sha256'] and desc.provenance['imported_count']==1


def test_projected_xy_transform_and_study_filter_preserve_counts(isolated_store):
    project=Transformer.from_crs(4326,32650,always_xy=True)
    x,y=project.transform(114.9,25.8)
    body=envelope(f'id;x;y\n001;{x};{y}\n002;300000;4000000\n003;nan;1\n',source_crs='EPSG:32650',
                  csv={'delimiter':';','x_field':'x','y_field':'y','invalid_rows':'skip','filter_bounds':[114.,25.,116.,27.]})
    with TestClient(app) as api:response=api.post('/v1/files/import',json=body)
    assert response.status_code==201,response.text
    desc,data=isolated_store.get_dataset(response.json()['resource']['id'])
    assert data['features'][0]['geometry']['coordinates']==pytest.approx([114.9,25.8])
    assert desc.provenance['invalid_row_count']==1 and desc.provenance['filtered_row_count']==1
    assert desc.provenance['invalid_row_examples']==[4]


def test_gb18030_tab_newlines_and_quoted_attributes(isolated_store):
    body=envelope('名称\tx\ty\n"学校\nA"\t114\t25\n'.encode('gb18030'),source_crs='EPSG:4326',
                  csv={'encoding':'gb18030','delimiter':'\t','x_field':'x','y_field':'y'})
    with TestClient(app) as api:
        assert api.post('/v1/files/inspect',json=body).json()['row_count']==1
        response=api.post('/v1/files/import',json=body)
    assert response.status_code==201,response.text
    assert isolated_store.get_dataset(response.json()['resource']['id'])[1]['features'][0]['properties']['名称']=='学校\nA'


@pytest.mark.parametrize('text,options',[
    ('x,x\n1,2',{}),('x,\n1,2',{}),('x,y\n"unterminated,2',{}),
    ('x,y\n181,25',{}),('x,y\n114,91',{}),('x,y\n114,inf',{}),
    ('x,y\n,25',{}),('x,y\n114,25,extra',{}),('x,y\n114,25',{'x_field':'unknown'}),
    ('x,y\n114,25',{'y_field':'x'}),('x,y\n114,25',{'filter_bounds':[120,20,110,30]}),
    ('x,y\n114,25',{'filter_bounds':[115,26,116,27]}),
])
def test_bad_csv_does_not_persist_partial_dataset(isolated_store,text,options):
    with TestClient(app) as api:
        response=api.post('/v1/files/import',json=envelope(text,source_crs='EPSG:4326',csv={'x_field':'x','y_field':'y',**options}))
    assert response.status_code==422,response.text
    assert isolated_store.list_datasets()==[]


def test_invalid_rows_are_not_silently_skipped(isolated_store):
    body=envelope('x,y\n114,25\nwrong,26',source_crs='EPSG:4326',csv={'x_field':'x','y_field':'y'})
    with TestClient(app) as api:
        response=api.post('/v1/files/import',json=body)
        assert response.status_code==422 and '3' in response.text
        body['csv']['invalid_rows']='skip'
        response=api.post('/v1/files/import',json=body)
    assert response.status_code==201
    assert response.json()['descriptor']['feature_count']==1


def test_csv_limits_apply_after_spatial_filter(isolated_store):
    text='x,y\n'+'100,20\n'*10001+'114,25\n'
    body=envelope(text,source_crs='EPSG:4326',csv={'x_field':'x','y_field':'y'})
    with TestClient(app) as api:
        assert api.post('/v1/files/import',json=body).status_code==413
        body['csv']['filter_bounds']=[113,24,115,26]
        response=api.post('/v1/files/import',json=body)
    assert response.status_code==201 and response.json()['descriptor']['feature_count']==1
    assert response.json()['descriptor']['provenance']['filtered_row_count']==10001
