"""Real Chromium + loopback service test. Requires playwright, Chromium and a
running disposable GeoSpace Web/GIS pair; explicitly opt in to synthetic projects.
The QGIS source below is a protocol fixture, not a native QGIS client.
"""
import argparse
import json
import math
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "integrations/desktop"))
from geospace_desktop import Client


def wait(fn, page, message, ms=10000):
    deadline = time.monotonic() + ms / 1000
    while time.monotonic() < deadline:
        value = fn()
        if value:
            return value
        page.wait_for_timeout(100)
    raise AssertionError(message)


def run(endpoint, executable, evidence):
    client = Client(endpoint, timeout=20)
    p = client.create_project('Browser map-link QA ' + uuid4().hex[:6]); pid=p['id']
    other = client.create_project('Browser map-link isolation ' + uuid4().hex[:6])['id']
    base=f'/v1/projects/{pid}'; links=base+'/map-links'
    # A visible, selectable single point. It is intentionally far from both remote extents.
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'map-link-site.geojson'
        path.write_text(json.dumps({'type':'FeatureCollection','features':[{'type':'Feature','properties':{'label':'QA site'},
                                      'geometry':{'type':'Point','coordinates':[104.07,30.67]}}]}))
        client.import_file(pid,path,'QA single site')
    current=client.api('GET',base)
    client.api('PATCH',base,{'revision':current['revision'],'view':{**current['view'],'crs':'EPSG:4326','center':[104.07,30.67],'zoom':10}})
    sid=str(uuid4())
    def publish(kind='viewport',seq=1):
        view=({'crs':'EPSG:3857','extent':[12900000,3350000,13000000,3450000]} if kind=='viewport'
              else {'crs':'EPSG:4326','extent':[-3.75,40.30,-3.65,40.40]})
        return client.api('POST',links+'/'+sid,{'host':'qgis','sequence':seq,'kind':kind,'view':view,
            **({'selection_count':2} if kind=='selection' else {})})
    def rows():return client.api('GET',links)['links']
    report={}
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=executable,headless=True,args=['--disable-dev-shm-usage','--no-sandbox','--disable-gpu'])
        page=browser.new_page(viewport={'width':1470,'height':960},device_scale_factor=1)
        page.set_default_timeout(8000)
        outgoing=[]; errors=[]
        def onrequest(req):
            if req.url.endswith('/api/geospace/request'):
                payload=req.post_data_json or {}
                if payload.get('method')!='GET':outgoing.append(payload)
        page.on('request',onrequest);page.on('pageerror',lambda err:errors.append(str(err)))
        def map_canvas():
            canvas=page.locator('.gs-frame[data-active=true] .gs-map .ol-viewport, .gs-center > .gs-map .ol-viewport')
            return canvas.first
        def coords():
            box=map_canvas().bounding_box();assert box
            x=box['x']+box['width']/2;y=box['y']+box['height']/2
            page.mouse.move(x-2,y);page.mouse.move(x,y);page.wait_for_timeout(130)
            raw=page.locator('.gs-coordinate-readout').inner_text()
            xy=[float(v) for v in re.findall(r'-?\d+(?:\.\d+)?',raw)]
            assert len(xy)==2, 'No real map pointer-coordinate readout: '+raw
            return xy
        def evidence_png(name):
            if evidence:
                d=Path(evidence);d.mkdir(parents=True,exist_ok=True)
                page.screenshot(path=str(d/name))
        def close_dialog():page.get_by_role('button',name='关闭桌面联动状态').click()
        def open_dialog():page.get_by_role('button',name=re.compile('^桌面联动：')).click()
        def follow():page.get_by_label('选择地图联动来源').select_option(sid);page.get_by_role('button',name='跟随所选来源').click();page.locator('.gs-map[data-map-link-follow=true]').wait_for()
        def near(a,b,tol=.004):return max(abs(a[i]-b[i]) for i in (0,1))<tol
        try:
            page.goto(endpoint+'/?view=desktop&project_id='+pid)
            map_canvas().wait_for();page.wait_for_timeout(1700)
            local=coords()
            before=client.api('GET',base);ctx=client.api('GET',base+'/context?detail=full');outgoing.clear()
            first=publish();open_dialog();follow();close_dialog()
            expected=[(first['wgs84_extent'][i]+first['wgs84_extent'][i+2])/2 for i in (0,1)]
            actual=coords();assert near(actual,expected), (actual,expected)
            publish('selection',2)
            wait(lambda:near(coords(),[-3.7,40.35]),page,'selection preview did not move real canvas')
            open_dialog();assert '2 个要素' in page.locator('.desk-link-range').inner_text()
            assert '本机选择集不变' in page.locator('.desk-map-link [role=status]').inner_text()
            evidence_png('follow-selection.png');close_dialog()
            client.api('POST',links+'/'+sid+'/close',{})
            wait(lambda:not page.locator('.gs-map[data-map-link-follow=true]').count(),page,'closed source remained on map')
            restored=coords();assert near(restored,local),(local,restored);page.wait_for_timeout(850)
            assert client.api('GET',base)==before, 'transient follow or restore changed persistent project'
            assert client.api('GET',base+'/context?detail=full')==ctx,'transient focus entered authoritative AI context'
            assert outgoing==[],[(x.get('method'),x.get('path')) for x in outgoing]
            assert client.api('GET',f'/v1/projects/{other}/map-links')=={'links':[]}
            report.update({'starting_center':local,'remote_projected_expected_wgs84_center':expected,
                'browser_pointer_wgs84_center':actual,'restored_center':restored,'follow_project_revision_unchanged':before['revision'],
                'follow_gateway_write_count':len(outgoing),'context_unchanged':True})
            # Select the real, loaded vector feature; publish an envelope only.
            box=map_canvas().bounding_box()
            page.mouse.click(box['x']+box['width']/2,box['y']+box['height']/2);page.wait_for_timeout(500)
            open_dialog();page.get_by_role('button',name='广播当前图面').click()
            drive=wait(lambda:next((r for r in rows() if r['host']=='geospace-web'),None),page,'browser did not publish')
            assert drive['kind']=='viewport' and drive['view']['crs']=='OGC:CRS84'
            page.get_by_role('button',name='所选要素范围').click()
            selected=wait(lambda:next((r for r in rows() if r['kind']=='selection'),None),page,
                  'actual vector click did not produce selected-feature envelope')
            assert selected['selection_count']==1 and selected['sequence']>drive['sequence']
            raw=selected['view']['extent'];assert near(raw[:2],[104.07,30.67],1e-6) and raw[:2]==raw[2:],raw
            e=selected['wgs84_extent'];assert e[0]<=104.07<=e[2] and e[1]<=30.67<=e[3]
            assert math.isclose(e[2]-e[0],.0002,abs_tol=1e-8) and math.isclose(e[3]-e[1],.0002,abs_tol=1e-8),e
            for req in outgoing:
                if req.get('path','').startswith(links+'/') and 'host' in req.get('body',{}):
                    assert not set(req['body'])-{'host','sequence','kind','selection_count','view'}
                    assert set(req['body']['view'])=={'crs','extent'}
            report.update({'drive_crs':drive['view']['crs'],'selection_count':1,'selected_bbox':e,'sequences':[drive['sequence'],selected['sequence']]})
            page.get_by_role('button',name='关闭联动').click();wait(lambda:not rows(),page,'stop did not close publisher')
            close_dialog()
            # With both panes linked by their ordinary project cameras, remote follow
            # remains private to the active actual OL view. Switching panes alone is an
            # intentional project edit, so baseline again after its own save settles.
            page.get_by_text('图面布局',exact=True).click();page.get_by_role('button',name='左右双图').click()
            page.get_by_text('图面布局',exact=True).click()
            page.get_by_label('视图联动',exact=True).select_option('camera')
            page.keyboard.press('Escape')
            page.wait_for_timeout(1700)
            grid_before=client.api('GET',base);outgoing.clear()
            assert grid_before['workspace']['link']=='camera' and grid_before['workspace']['active_pane_id']=='p1'
            sid=str(uuid4());publish();open_dialog();follow();close_dialog()
            assert page.locator('.gs-frame[data-active=true] .gs-map[data-map-link-follow=true]').count()==1
            assert page.locator('.gs-frame[data-active=false] .gs-map[data-map-link-follow=true]').count()==0
            assert near(coords(),expected)
            page.wait_for_timeout(900)
            assert client.api('GET',base)==grid_before,'remote movement dirtied linked project cameras'
            assert outgoing==[],outgoing
            page.get_by_role('button',name='图面 2',exact=True).first.click()
            wait(lambda:not page.locator('.gs-map[data-map-link-follow=true]').count(),page,'pane switch kept previous camera')
            page.wait_for_timeout(1000);switched=client.api('GET',base);outgoing.clear()
            assert switched['workspace']['active_pane_id']=='p2'
            for pane in switched['workspace']['panes']:
                assert not near(pane['view']['center'],expected),pane
            publish('selection',2);page.wait_for_timeout(1700)
            assert not page.locator('.gs-map[data-map-link-follow=true]').count() and not outgoing,outgoing
            assert client.api('GET',base)==switched
            report.update({'linked_2d_panes_no_project_write':True,'pane_switch_stopped':True})
            client.api('POST',links+'/'+sid+'/close',{})
            # Start following again, then switch the active project without navigating the document.
            sid=str(uuid4());publish();open_dialog();follow();close_dialog()
            page.get_by_label('选择GIS工程').select_option(other)
            wait(lambda:not page.locator('.gs-map[data-map-link-follow=true]').count(),page,'project switch kept prior camera')
            publish('selection',2);page.wait_for_timeout(1800)
            assert not page.locator('.gs-map[data-map-link-follow=true]').count()
            assert client.api('GET',f'/v1/projects/{other}/map-links')=={'links':[]}
            client.api('POST',links+'/'+sid+'/close',{})
            assert not errors,errors
            report.update({'project_switch_stopped':True,'browser_errors':errors})
        except Exception:
            if evidence:
                d=Path(evidence);d.mkdir(parents=True,exist_ok=True)
                page.screenshot(path=str(d/'failure.png'));(d/'failure.txt').write_text(page.locator('body').inner_text(),encoding='utf-8')
            raise
        finally:browser.close()
    return report


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--endpoint',required=True);ap.add_argument('--chromium',default=os.getenv('CHROMIUM','/usr/bin/chromium'))
    ap.add_argument('--evidence');ap.add_argument('--create-synthetic-projects',required=True,action='store_true')
    args=ap.parse_args();print(json.dumps(run(args.endpoint,args.chromium,args.evidence),ensure_ascii=False,indent=2))
