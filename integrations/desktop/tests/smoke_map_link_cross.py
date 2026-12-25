"""Opt-in cross-client test: real Chromium + native PyQGIS/Qt harness.

Start the matching source Web+GIS using a NEW disposable data directory.
From the repo root, with Playwright installed in the test Python:

    python integrations/desktop/tests/smoke_map_link_cross.py \
      --endpoint http://127.0.0.1:18780 --qgis-python /usr/bin/python3 \
      --chromium /path/to/chromium --zip /path/to/geospace-qgis-0.2.2.zip \
      --output /new/test-output --create-synthetic-project

No keys, original datasets or native ArcGIS Pro required. Uses a native QGIS
component harness, not the separately launched full QGIS application. Refuses
a nonempty service or output directory; only creates a synthetic test project.
"""
import argparse,os,sys,time,json,re,math,subprocess,zipfile,shutil
from pathlib import Path,PurePosixPath
from playwright.sync_api import sync_playwright,expect
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from geospace_desktop import Client

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--endpoint',required=True)
parser.add_argument('--qgis-python',required=True,type=Path)
parser.add_argument('--chromium',required=True,type=Path)
parser.add_argument('--zip',required=True,type=Path)
parser.add_argument('--output',required=True,type=Path)
parser.add_argument('--create-synthetic-project',action='store_true',required=True)
args=parser.parse_args()
root=args.output.resolve()
origin=args.endpoint
client=Client(origin,timeout=10)
if client.projects():parser.error('use a new empty disposable GeoSpace data directory')
if root.exists():parser.error('--output must be a new directory')
root.mkdir(parents=True)
installed=root/'installed'
with zipfile.ZipFile(args.zip) as archive:
    for item in archive.infolist():
        path=PurePosixPath(item.filename)
        if not path.parts or path.parts[0]!='geospace' or '..' in path.parts or '\\' in item.filename:
            parser.error('unexpected ZIP member')
        if path.suffix not in ('.py','.txt'):continue
        target=installed.joinpath(*path.parts)
        target.parent.mkdir(parents=True,exist_ok=True)
        with archive.open(item) as source,target.open('xb') as output:shutil.copyfileobj(source,output)
p=client.create_project('Map-link cross host synthetic')
pid=p['id']
# Explicit initial camera INSIDE EPSG:32650 but apart from QGIS selection.
p=client.api('PATCH',f'/v1/projects/{pid}',{'revision':p['revision'],'view':{**p['view'],'center':[116.4,29.45],'zoom':11}})
(root/'project.txt').write_text(pid)
env={**os.environ,'CROSS_PROJECT':pid,'CROSS_ROOT':str(root),'CROSS_ORIGIN':origin,'QT_QPA_PLATFORM':'offscreen'}
with (root/'qgis-host.log').open('w') as logs:
 host=subprocess.Popen([str(args.qgis_python.resolve()),'-u',str(Path(__file__).with_name('cross_map_link_qgis.py').resolve())],env={**env,'PYTHONPATH':os.pathsep.join((str(installed),str(Path(__file__).resolve().parent)))},stdout=logs,stderr=logs)
def wait(fn,seconds=30,name='condition'):
 end=time.monotonic()+seconds
 while time.monotonic()<end:
  v=fn()
  if v:return v
  if host.poll() is not None:raise AssertionError('QGIS harness exited: '+str(host.returncode))
  time.sleep(.15)
 raise AssertionError('timeout: '+name)
def state():
 f=root/'qgis-state.json'
 return json.loads(f.read_text()) if f.exists() else {}
seq=0
def command(action,**kw):
 global seq
 seq+=1;temp=root/'cmd.tmp';temp.write_text(json.dumps({'seq':seq,'action':action,**kw}));temp.replace(root/'command.json')
 return wait(lambda:s if (s:=state()).get('command')==seq else None,name=action)
def row(kind=None,which='qgis'):
 return next((r for r in client.map_links(pid) if r['host']==which and (kind is None or r['kind']==kind)),None)
def middle(a):return [(a[0]+a[2])/2,(a[1]+a[3])/2]
def read_center(page):
 box=page.locator('.gs-map[data-map-link-follow=true] .ol-viewport').bounding_box()
 assert box
 page.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2)
 label=page.locator('.gs-coordinate-readout')
 expect(label).not_to_be_empty(timeout=10000)
 s=label.inner_text()
 ns=[float(n) for n in re.findall(r'[-+]?[0-9]+(?:\.[0-9]+)?',s)]
 assert len(ns)>=2,s
 if '°' in s:return ns[:2],s
 # Default GeoSpace projection is EPSG:3857; saved project input is untouched.
 x,y=ns[:2];return [x/6378137*180/math.pi,(2*math.atan(math.exp(y/6378137))-math.pi/2)*180/math.pi],s
try:
 q=wait(lambda:row('viewport'),name='native QGIS publisher')
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=str(args.chromium.resolve()),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader'])
  page=browser.new_page(viewport={'width':1440,'height':960})
  errors=[];page.on('pageerror',lambda err:errors.append(str(err)))
  page.goto(origin+'/?project_id='+pid+'&view=desktop',wait_until='domcontentloaded')
  toggle=page.get_by_role('button',name=re.compile('^桌面联动：'))
  expect(toggle).to_be_visible(timeout=30000);page.wait_for_timeout(4000)
  baseline=client.project(pid);rev=baseline['revision']
  toggle.click()
  source=page.get_by_role('combobox',name='选择地图联动来源')
  expect(source.locator('option[value="'+q['session_id']+'"]')).to_be_attached(timeout=15000)
  source.select_option(q['session_id']);page.get_by_role('button',name='跟随所选来源').click()
  expect(page.locator('.desk-link-range')).to_contain_text('经纬度范围',timeout=15000)
  page.get_by_role('button',name='关闭桌面联动状态').click()
  expect(page.locator('.gs-map[data-map-link-follow=true]')).to_be_visible(timeout=15000)
  page.wait_for_timeout(1600);center,cursor=read_center(page);expected=middle(q['wgs84_extent'])
  assert math.dist(center,expected)<0.08,(center,expected,cursor)
  assert client.project(pid)['revision']==rev, (client.project(pid)['revision'],rev)
  assert [r['host'] for r in client.map_links(pid)]==['qgis']
  command('focus');select=wait(lambda:row('selection'),name='native selection focus')
  assert select['selection_count']==2
  # Let actual browser follow the new selection; marker still follows same SID.
  toggle.click();expect(page.locator('.desk-link-range')).to_contain_text('2 个要素',timeout=15000)
  page.get_by_role('button',name='关闭桌面联动状态').click()
  page.wait_for_timeout(1100);center2,cursor2=read_center(page);expected2=middle(select['wgs84_extent'])
  assert math.dist(center2,expected2)<0.04,(center2,expected2,cursor2)
  assert client.project(pid)['revision']==rev
  assert [r['host'] for r in client.map_links(pid)]==['qgis']
  # Stop local follower, source camera restored, deliberately become Web publisher.
  toggle.click();page.get_by_role('button',name='关闭联动').click()
  expect(page.locator('.gs-map[data-map-link-follow=true]')).to_have_count(0)
  page.get_by_role('button',name='广播当前图面').click()
  web=wait(lambda:row('viewport','geospace-web'),name='Web publisher')
  # Only after explicitly selecting Web source, QGIS is follower and retires its old publisher.
  command('follow',sid=web['session_id'])
  ws=wait(lambda:s if (s:=state()).get('last_seq',0)>0 and s.get('target',[None])[0]==web['session_id'] else None,name='QGIS applying Web viewport')
  assert ws['selected']==2 and ws['driver_sid'] is None and ws['last_area']==web['wgs84_extent'],ws
  qcenter=middle(ws['extent_wgs84']);wcenter=middle(web['wgs84_extent'])
  assert math.dist(qcenter,wcenter)<0.08,(qcenter,wcenter)
  wait(lambda:all(x['host']=='geospace-web' for x in client.map_links(pid)),name='old QGIS source retired')
  assert client.project(pid)['revision']==rev
  page.get_by_role('button',name='关闭联动').click()
  wait(lambda:client.map_links(pid)==[] or None,name='close Web source')
  qoff=wait(lambda:s if (s:=state()).get('mode')=='off' else None,name='source disappearance stops QGIS')
  assert qoff['selected']==2
  assert client.project(pid)['revision']==rev
  browser.close()
  result={'qgis_to_web_viewport':True,'qgis_to_web_selection_focus':True,'viewport_center_error_degrees':math.dist(center,expected),'selection_center_error_degrees':math.dist(center2,expected2),'web_to_qgis_viewport':True,'reverse_center_error_degrees':math.dist(qcenter,wcenter),'preserved_qgis_selection':2,'no_follow_echo':True,'no_project_revision_change':True,'source_disappears_stops_follow':True,'browser_page_errors':errors,'native_windows_verified':False}
  assert not errors,errors
  (root/'cross-receipt.json').write_text(json.dumps(result,indent=2,ensure_ascii=False))
  print(json.dumps(result,indent=2,ensure_ascii=False))
finally:
 try:command('off')
 except:pass
 try:
  seq+=1;(root/'command.json').write_text(json.dumps({'seq':seq,'action':'exit'}))
  host.wait(timeout=10)
 except:host.terminate()
