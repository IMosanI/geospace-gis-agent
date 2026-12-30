"""Render print examples from the output directory of validate_native_study.py."""
import csv
import json
from pathlib import Path
import sys
from fastapi.testclient import TestClient
from app.cartography_engine.studio import Sheet, render
from app.store import Store, get_store
from app.workspace_store import WorkspaceStore
from app.main import app


def main(root):
    store = Store(root/'gis-data/geospace.sqlite3')
    project = WorkspaceStore(store).get_project((root/'pid').read_text().strip())
    layers = {l.name:l.resource for l in project.layers}
    output = root/'paper'
    output.mkdir(exist_ok=True)
    app.dependency_overrides[get_store] = lambda:store
    maps=[]
    with TestClient(app) as client:
        for year in ['2001','2011','2021','delta']:
            change = year=='delta'
            params = dict(source=dict(kind='raster',id=layers['RSEI_'+year].id),
                preset='print',layout_style='publication',figsize=[85/25.4,88/25.4],dpi=300,fmt='pdf',
                projection='epsg:32650',legend_loc='outside bottom',title='2001–2021' if change else year,
                source_label='Ganzhou RSEI  /  '+year+'.tif',
                legend_title='ΔRSEI' if change else 'RSEI',vmin=-.36 if change else .35,vmax=.36 if change else .95,
                cmap='BrBG' if change else 'YlGn',stretch='none')
            response = client.post('/v1/runs',json=dict(tool_id='map.raster',input=params))
            if response.status_code!=201:
                raise RuntimeError(response.text[:500])
            if not change:
                maps.append(dict(kind='map',asset=response.json()['artifact_id']))
            obj = client.get('/v1/artifacts/'+response.json()['artifact_id']).json()
            for ext in ['png','pdf']:
                data = client.get(obj['downloads']['map.'+ext])
                data.raise_for_status()
                (output/(year+'.'+ext)).write_bytes(data.content)
            print(year,str(obj['metadata'].get('layout_qa'))[:300])
    for ext in ['pdf','png']:
        series=Sheet(width=180,height=82,columns=3,panels=maps,shared=True,dpi=300,fmt=ext)
        (output/('series.'+ext)).write_bytes(render(series,store))
    rows=list(csv.DictReader((root/'counties.csv').open(encoding='utf-8-sig')))
    chart=dict(kind='bars',names=['ΔRSEI'],series=[[float(r['平均变化']) for r in rows]],
               labels=[r['县区'] for r in rows],limit=18,decimals=4,order='desc',xlabel='ΔRSEI',
               title='赣州市各县区平均 RSEI 变化量（2001–2021）')
    sheet=dict(width=180,height=140,dpi=300,signed=True,palette='earth',panels=[chart])
    (output/'counties.json').write_text(json.dumps(sheet,ensure_ascii=False))
    for ext in ['pdf','png','svg']:
        (output/('counties.'+ext)).write_bytes(render(Sheet(**sheet,fmt=ext),store))


if __name__=='__main__':
    main(Path(sys.argv[1]))
