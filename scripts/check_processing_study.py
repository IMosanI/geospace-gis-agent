"""Check a saved GeoSpace model run against the original county boundaries and TIFFs."""
import csv
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import rasterio
from rasterio.features import geometry_mask


def check(source, home, destination):
    run = json.loads((home/'run.json').read_text())
    assert run['status'] == 'succeeded' and len(run['outputs']) == 4
    db = sqlite3.connect((home/'gis-data/geospace.sqlite3').resolve().as_uri()+'?mode=ro', uri=True)
    zones = json.loads((source/'county.geojson').read_text())['features']
    rows = []
    for output in run['outputs']:
        period = output['node_id'].removeprefix('out')
        assert period in ('2001','2011','2021','delta')
        body = json.loads(db.execute('SELECT body FROM artifacts WHERE id=?', (output['artifact_id'],)).fetchone()[0])
        assert body['metadata']['algorithm_id'] == 'native:zonalstatisticsfb'
        by_id = {f['properties']['adcode']: f['properties'] for f in body['features']}
        assert len(by_id) == len(zones) == len(body['features']) == 18
        with rasterio.open(source/(period+'.tif')) as ds:
            assert ds.crs.to_epsg() == 4326
            grid = ds.read(1, masked=True).astype('float64')
            for zone in zones:
                p = by_id[zone['properties']['adcode']]
                mask = geometry_mask([zone['geometry']], grid.shape, ds.transform, invert=True)
                values = grid[mask].compressed()
                rows.append([period,p['adcode'],p['name'],p['z_count'],len(values),p['z_mean'],values.mean(),abs(p['z_mean']-values.mean())])
        print(period, sum(r[3] for r in rows[-18:]), sum(r[3]!=r[4] for r in rows[-18:]),max(r[-1] for r in rows[-18:]))
    destination.mkdir(exist_ok=True,parents=True)
    with (destination/'counties.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w = csv.writer(f,lineterminator='\n')
        w.writerow(['时期','区划代码','县区','QGIS像元数','独立像元数','QGIS均值','独立均值','绝对误差'])
        w.writerows(rows)
    graph = run['graph']
    for node in graph['nodes']:
        if node['kind']=='input':
            node['layer_id']=None
    (destination/'ganzhou.json').write_text(json.dumps(graph,ensure_ascii=False,indent=2)+'\n')
    assert len({r[0] for r in rows})==4 and all(r[3]==r[4] and r[-1]<1e-10 for r in rows)


if __name__=='__main__':
    check(*map(Path,sys.argv[1:]))
