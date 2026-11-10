import base64
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pyogrio import raw
from shapely.geometry import Point
from app.main import app
from app.file_resources import MAX_CSV_BYTES,MAX_FILE_BYTES

def test_large_csv_is_bounded_but_can_filter_realistic_shopping_records(isolated_store):
    # More than the old 16 MiB ceiling, with only one requested category.
    payload='x,y,kind,note\n'+'114,25,other,'+'a'*1000+'\n'
    payload+=''.join('114,25,other,'+'x'*1000+'\n' for _ in range(17000))
    payload+='114,25,supermarket,selected\n'
    blob=payload.encode();assert MAX_FILE_BYTES<len(blob)<MAX_CSV_BYTES
    with TestClient(app) as api:
        response=api.post('/v1/files/import',json={'filename':'shopping.csv','content_base64':base64.b64encode(blob).decode(),
            'source_crs':'EPSG:4326','csv':{'x_field':'x','y_field':'y','filter_field':'kind','filter_values':['supermarket']}})
    assert response.status_code==201,response.text
    descriptor=response.json()['descriptor'];assert descriptor['feature_count']==1
    assert descriptor['provenance']['filtered_row_count']==17001


@pytest.mark.parametrize('options',[
    {'filter_field':'kind'},{'filter_values':['x']},{'filter_field':'missing','filter_values':['x']},
])
def test_csv_filter_must_be_explicit_valid_and_never_ignored(options):
    with TestClient(app) as api:
        response=api.post('/v1/files/import',json={'filename':'points.csv','content_base64':base64.b64encode(b'x,y,kind\n114,25,x').decode(),
            'source_crs':'EPSG:4326','csv':{'x_field':'x','y_field':'y',**options}})
    assert response.status_code==422


def test_gpkg_spatial_filter_and_pagination_keep_fids_without_missing_or_duplicate_features(tmp_path,isolated_store):
    path=tmp_path/'roads.gpkg'
    raw.write(path,geometry=np.array([Point(114+i*.001,25).wkb for i in range(7)],dtype=object),
              field_data=[np.arange(7)],fields=['value'],layer='points',driver='GPKG',geometry_type='Point',crs='EPSG:4326')
    body={'filename':'roads.gpkg','content_base64':base64.b64encode(path.read_bytes()).decode(),'filter_bounds':[114.0005,24,114.0055,26],'feature_limit':2}
    values=[];ids=[];offset=0
    with TestClient(app) as api:
        for _ in range(3):
            response=api.post('/v1/files/import',json={**body,'feature_offset':offset})
            assert response.status_code==201,response.text
            result=response.json();d,collection=isolated_store.get_dataset(result['resource']['id'])
            values.extend(f['properties']['value'] for f in collection['features']);ids.extend(f['id'] for f in collection['features'])
            assert d.provenance['source_feature_count']==7
            if not result['has_more']:break
            offset=result['next_offset']
    assert values==[1,2,3,4,5] and len(ids)==len(set(ids))
    assert offset==4 and result['next_offset'] is None


def test_out_of_bounds_and_ambiguous_paging_is_rejected():
    with TestClient(app) as api:
        for params in [{'feature_offset':1},{'feature_limit':10001},{'filter_bounds':[115,26,114,25]}]:
            response=api.post('/v1/files/inspect',json={'filename':'roads.gpkg','content_base64':'',**params})
            assert response.status_code==422
