"""Native QGIS/Qt + offline and optional real HTTP map-link acceptance.

Portable Pythons skip if PyQGIS is absent. Set GEOSPACE_QGIS_MAP_LINK_E2E_ORIGIN
only for a NEW, disposable GeoSpace Web/GIS service. Optionally set
GEOSPACE_QGIS_MAP_LINK_E2E_ZIP to exercise the actual distributable. This uses a native iface
harness, not a claim of launching the full QGIS Desktop application.
"""
import importlib
import math
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
import tempfile
import time
from copy import deepcopy
from threading import Event
import unittest
import uuid
import zipfile

from test_qgis_interop import QgsApplication, stage_plugin

if QgsApplication:
    from qgis.PyQt.QtCore import QThread
    from qgis.core import (QgsCoordinateReferenceSystem as CRS, QgsFeature, QgsGeometry,
                           QgsProject, QgsRectangle, QgsVectorLayer)
    from test_qgis_interop import Iface


ORIGIN = os.getenv('GEOSPACE_QGIS_MAP_LINK_E2E_ORIGIN')
PACKAGE = os.getenv('GEOSPACE_QGIS_MAP_LINK_E2E_ZIP')


def beacon(sid, host='geospace-web', seq=1, extent=(115.8, 29, 116.3, 29.4), kind='viewport'):
    return {'session_id': sid, 'host': host, 'kind': kind, 'sequence': seq, 'wgs84_extent': list(extent)}


class Capture:
    origin = 'http://127.0.0.1:18780'
    def __init__(self):
        self.posts, self.closes, self.rows, self.reads = [], [], [], []
        self.hold_read, self.hold_write = None, None
        self.read_started, self.write_started = Event(), Event()
    def publish_map_link(self, pid, sid, body):
        self.write_started.set()
        if self.hold_write: self.hold_write.wait(4)
        self.posts.append((pid, sid, deepcopy(body)))
    def close_map_link(self, pid, sid): self.closes.append((pid, sid))
    def map_links(self, pid):
        rows = deepcopy(self.rows)
        self.reads.append(pid)
        self.read_started.set()
        if self.hold_read: self.hold_read.wait(4)
        return rows


@unittest.skipUnless(QgsApplication, 'requires QGIS Python and Qt')
class NativeMapLink(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='geospace-native-maplink-')
        if PACKAGE:
            assert 'geospace' not in sys.modules, 'run the packaged acceptance as a standalone test'
            # Only install plugin sources under the geospace/ package, like QGIS.
            with zipfile.ZipFile(PACKAGE) as archive:
                for item in archive.infolist():
                    path = PurePosixPath(item.filename)
                    if not path.parts or path.parts[0] != 'geospace' or '..' in path.parts or chr(92) in item.filename:
                        raise ValueError('unexpected plugin ZIP member')
                    if path.suffix not in ('.py', '.txt'): continue
                    target = Path(cls.temp.name).joinpath(*path.parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(item) as src, target.open('xb') as dst: shutil.copyfileobj(src, dst)
        else:
            stage_plugin(cls.temp.name)
        sys.path.insert(0, cls.temp.name)
        QgsApplication.setPrefixPath(os.getenv('QGIS_PREFIX_PATH', '/usr'), True)
        cls.app = QgsApplication.instance() or QgsApplication([], True)
        cls.app.initQgis()
        cls.mod = importlib.import_module('geospace.plugin')
        cls.native = importlib.import_module('geospace.map_link')

    @classmethod
    def tearDownClass(cls):
        sys.path.remove(cls.temp.name)
        cls.temp.cleanup()

    def setUp(self):
        self.iface = Iface()
        self.iface.window.resize(1200, 900)
        self.plugin = self.mod.GeoSpacePlugin(self.iface)
        self.plugin.initGui(); self.plugin.show()
        self.api = Capture()
        self.plugin.select_project(self.api, 'first')
        self.link = self.plugin.map_link
        self.canvas = self.iface.canvas
        self.canvas.setExtent(QgsRectangle(115.8, 29, 116.2, 29.3))
        self.pump(.08)

    def tearDown(self):
        for ev in [self.api.hold_write, self.api.hold_read]:
            if ev: ev.set()
        if not self.plugin.closing:
            self.plugin.unload()
        self.pump(.04)
        self.iface.set_layer(None)
        self.canvas.stopRendering()
        QgsProject.instance().clear()
        self.iface.window.close(); self.iface.window.deleteLater()
        self.pump(.04)

    def pump(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents(); time.sleep(.005)

    def until(self, check, seconds=8):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            value = check()
            if value: return value
            time.sleep(.015)
        self.fail('timed out: ' + self.link.note.text() + ' / ' + self.plugin.status.text())

    def mode(self, mode):
        self.link.mode_box.setCurrentIndex(self.link.mode_box.findData(mode))

    def choose(self, sid):
        i = self.link.sources.findData(sid)
        self.assertGreater(i, 0)
        self.link.sources.setCurrentIndex(i)
        self.link.sources.activated.emit(i)

    def layer(self):
        native = QgsVectorLayer('Point?crs=EPSG:4326&field=private_field:string', 'private-location-name', 'memory')
        features = []
        for x, y in [(116.1, 29.2), (116.2, 29.4), (0, 0)]:
            f = QgsFeature(native.fields()); f['private_field'] = 'private attribute'; f.setGeometry(QgsGeometry.fromWkt(f'POINT({x} {y})'))
            features.append(f)
        ok, features = native.dataProvider().addFeatures(features); self.assertTrue(ok)
        native.updateExtents(); QgsProject.instance().addMapLayer(native); self.iface.set_layer(native)
        return native, [f.id() for f in features]

    def test_driver_opt_in_frozen_selection_exact_point_and_ordered_close(self):
        native, ids = self.layer()
        native.selectByIds(ids[:2])
        self.pump(.5)
        self.assertEqual((self.api.posts, self.api.reads), ([], []))
        self.mode('drive'); self.until(lambda: self.api.posts and not self.link.writing)
        pid, sid, first = self.api.posts[0]
        self.assertEqual((pid, uuid.UUID(sid).version, first['host'], first['kind']), ('first', 4, 'qgis', 'viewport'))
        self.assertEqual(set(first), {'host','kind','sequence','view'})
        self.assertEqual(first['view']['crs'], 'EPSG:4326')
        self.link.focus.click(); self.until(lambda: self.api.posts[-1][2]['kind'] == 'selection' and not self.link.writing)
        body = self.api.posts[-1][2]
        self.assertEqual(set(body), {'host','kind','sequence','view','selection_count'})
        self.assertEqual(body['view'], {'crs':'EPSG:4326','extent':[116.1,29.2,116.2,29.4]})
        self.assertEqual(body['selection_count'],2)
        native.selectByIds([ids[-1]])
        self.canvas.setExtent(QgsRectangle(115,28,117,30))
        self.pump(.55)
        self.assertEqual(self.api.posts[-1][2], body)
        self.link.last_sent -= 22; self.link.publish()  # force heartbeat without a 20s sleep
        self.until(lambda: self.api.posts[-1][2]['sequence'] > body['sequence'] and not self.link.writing)
        self.assertEqual(self.api.posts[-1][2]['view'],body['view'])
        self.link.focus.click(); self.until(lambda: self.api.posts[-1][2].get('selection_count') == 1 and not self.link.writing)
        self.assertEqual(self.api.posts[-1][2]['view']['extent'], [0,0,0,0])
        self.link.resume.click(); self.until(lambda: self.api.posts[-1][2]['kind']=='viewport' and not self.link.writing)
        self.assertNotIn('selection_count', self.api.posts[-1][2]); self.assertEqual(native.selectedFeatureIds(),[ids[-1]])
        self.plugin.select_project(self.api, 'second'); self.until(lambda: self.api.closes == [('first', sid)])
        self.assertEqual(self.link.mode,'off'); self.assertTrue(all(x[0]=='first' for x in self.api.posts))

    def test_follow_exact_source_projection_no_echo_no_reapply_or_switch(self):
        layer, ids = self.layer(); layer.selectByIds([ids[0]])
        self.canvas.setDestinationCrs(CRS('EPSG:3857')); self.canvas.setExtent(QgsRectangle(-5000, -5000, 5000, 5000))
        sid, other = str(uuid.uuid4()), str(uuid.uuid4())
        self.api.rows = [beacon(other,'arcgis-pro'),beacon(sid,seq=3,kind='selection')]
        self.mode('follow'); self.until(lambda:self.link.sources.count()==3 and not self.link.reading)
        self.assertIsNone(self.link.target); self.assertEqual(self.link.sources.currentIndex(),0)
        calls = []; original = self.link.apply
        def checked(row):
            calls.append(QThread.currentThread()==self.app.thread()); original(row)
        self.link.apply = checked
        self.choose(sid); self.until(lambda: self.link.last_seq==3)
        # Independent analytic EPSG:3857 oracle (meters, visual x/y order), not API's transform.
        w,s,e,n = self.api.rows[1]['wgs84_extent']; k=6378137
        x=lambda lon:k*math.radians(lon); y=lambda lat:k*math.log(math.tan(math.pi/4+math.radians(lat)/2))
        self.assertAlmostEqual(self.canvas.center().x(), (x(w)+x(e))/2, delta=3)
        self.assertAlmostEqual(self.canvas.center().y(), (y(s)+y(n))/2, delta=3)
        self.assertGreater(self.canvas.extent().width(), 10000)
        self.assertEqual(layer.selectedFeatureIds(),[ids[0]]); self.assertFalse(layer.isEditable())
        self.assertIs(self.iface.activeLayer(),layer)
        # User can pan locally; duplicate/out-of-order and identical-area heartbeats must not snap back.
        self.canvas.setExtent(QgsRectangle(-30000,-30000,30000,30000)); local = self.canvas.extent().toString(6)
        for seq in (3,2,4):
            self.api.rows[1]['sequence'] = seq; self.link.discover(); self.until(lambda: not self.link.reading)
            self.assertEqual(self.canvas.extent().toString(6),local)
        self.assertEqual(self.link.last_seq,4); self.assertTrue(all(calls)); self.assertEqual(self.api.posts,[])
        self.api.rows = [beacon(other,seq=99)]; self.link.discover(); self.until(lambda:self.link.mode=='off')
        self.assertIsNone(self.link.target); self.assertEqual(self.canvas.extent().toString(6), local)
        self.assertFalse(self.api.posts); self.assertEqual(layer.selectedFeatureIds(),[ids[0]])

    def test_late_read_ignored_and_native_crs_change_revokes_driver(self):
        sid = str(uuid.uuid4()); self.api.rows = [beacon(sid)]
        self.mode('follow'); self.until(lambda:self.link.sources.count()==2 and not self.link.reading)
        self.api.read_started.clear(); self.api.hold_read = Event()
        self.choose(sid); self.until(self.api.read_started.is_set)
        old = self.canvas.extent().toString(6)
        self.plugin.select_project(self.api, 'next'); self.api.hold_read.set(); self.pump(.25)
        self.assertEqual(self.link.mode,'off'); self.assertEqual(self.canvas.extent().toString(6),old)
        self.assertEqual(self.link.last_seq,0); self.assertFalse(self.api.posts)
        # If the initial publish is still in flight, guarantee close comes last.
        self.api.hold_write=Event(); self.mode('drive'); self.until(self.api.write_started.is_set)
        sid = self.link.driver.sid
        self.canvas.setDestinationCrs(CRS('EPSG:32650')); self.assertEqual(self.link.mode,'off')
        self.pump(.1); self.assertFalse(self.api.closes)
        self.api.hold_write.set(); self.until(lambda: self.api.closes == [('next',sid)])
        self.assertFalse(self.link.beat.isActive()); self.assertFalse(self.link.poll.isActive())
        self.assertTrue(all(x[:2] == ('next',sid) for x in self.api.posts))

    def test_dock_hide_disconnect_native_project_switch_and_unload_each_revoke(self):
        def start():
            self.mode('drive')
            self.until(lambda: self.link.driver is not None and self.link.last_body is not None)
            return self.link.driver.sid
        first = start(); self.plugin.dock.hide(); self.until(lambda: ('first',first) in self.api.closes)
        self.plugin.dock.show(); self.pump(.12); self.assertEqual(self.link.mode,'off')
        second = start(); self.plugin.disconnect(); self.until(lambda: ('first',second) in self.api.closes)
        self.assertFalse(self.link.mode_box.isEnabled()); self.plugin.select_project(self.api,'third')
        third = start(); QgsProject.instance().clear(); self.until(lambda: ('third',third) in self.api.closes)
        self.assertEqual(self.link.mode,'off')
        final = start(); self.plugin.unload()
        self.assertIn(('third',final), self.api.closes); count=len(self.api.posts)
        self.pump(.12); self.assertEqual(len(self.api.posts),count)
        self.assertEqual(len({first,second,third,final}),4)

    def test_reused_sid_wrong_host_or_outside_native_crs_is_never_applied(self):
        self.canvas.setDestinationCrs(CRS('EPSG:32650')); self.canvas.setExtent(QgsRectangle(400000,3200000,440000,3240000))
        sid = str(uuid.uuid4()); self.api.rows = [beacon(sid)]
        self.mode('follow'); self.until(lambda:self.link.sources.count()==2); self.choose(sid)
        self.until(lambda:self.link.last_seq==1); old = self.canvas.extent().toString(6)
        self.api.rows = [beacon(sid, 'qgis', 2,(-75,39,-74,40))]; self.link.discover()
        self.until(lambda:self.link.mode=='off'); self.assertEqual(self.canvas.extent().toString(6),old)
        self.mode('follow'); self.until(lambda:self.link.sources.count()==2); self.choose(sid)
        self.until(lambda:self.link.mode=='off'); self.assertIn('适用区域',self.link.note.text())
        self.assertEqual(self.canvas.extent().toString(6),old); self.assertFalse(self.api.posts)

    def test_custom_crs_is_transformed_not_relabeled_and_invalid_rejected(self):
        custom=CRS(); self.assertTrue(custom.createFromProj('+proj=tmerc +lat_0=0 +lon_0=116.2 +k=1 +x_0=1000 +y_0=0 +ellps=WGS84 +units=m +no_defs'))
        self.assertNotRegex(custom.authid(),r'^EPSG:'); result=self.native.source_view([1000,0,1000,0],custom)
        self.assertEqual(result['crs'],'EPSG:4326'); self.assertAlmostEqual(result['extent'][0],116.2,places=6)
        self.assertAlmostEqual(result['extent'][1],0,places=6)
        with self.assertRaises(ValueError): self.native.source_view([1,1,2,2], CRS(), area=True)
        native, ids=self.layer(); self.assertFalse(native.selectedFeatureIds())
        self.mode('drive'); self.until(lambda:self.api.posts and not self.link.writing)
        self.link.focus.click(); self.assertIn('未选中',self.link.note.text()); self.assertIsNone(self.link.held)

    @unittest.skipUnless(ORIGIN,'requires NEW disposable GeoSpace Web/GIS on GEOSPACE_QGIS_MAP_LINK_E2E_ORIGIN')
    def test_native_plus_real_web_gis_contract(self):
        client=importlib.import_module('geospace.geospace_desktop').Client(ORIGIN,timeout=15)
        self.assertEqual(client.projects(),[], 'use an empty disposable service')
        pid=client.create_project('QGIS map-link acceptance')['id']; self.plugin.select_project(client,pid)
        public=client.project(pid); self.assertIn('revision',public)
        self.assertIn('view',public); self.assertIn('layers',public)
        native, ids=self.layer(); native.selectByIds([ids[0]])
        self.canvas.setDestinationCrs(CRS('EPSG:32650')); self.canvas.setExtent(QgsRectangle(411000,3208000,440000,3240000))
        self.assertEqual(client.map_links(pid), []); self.mode('drive')
        src=self.until(lambda:client.map_links(pid))[0]; self.assertEqual((src['host'],src['kind'],src['view']['crs']),('qgis','viewport','EPSG:32650'))
        self.assertTrue(114 < src['wgs84_extent'][0] < 118); self.assertTrue(27 < src['wgs84_extent'][1] < 31)
        self.link.focus.click()
        def selection(): return next((r for r in client.map_links(pid) if r['kind']=='selection'),None)
        focus=self.until(selection); self.assertEqual(focus['selection_count'],1); self.assertEqual(focus['view']['extent'],[116.1,29.2,116.1,29.2]); self.assertTrue(focus['wgs84_extent'][2]>focus['wgs84_extent'][0])
        self.mode('off'); self.until(lambda:not client.map_links(pid))
        web=str(uuid.uuid4()); body={'host':'geospace-web','sequence':1,'kind':'selection','selection_count':2,'view':{'crs':'OGC:CRS84','extent':[115.9,29.1,116.2,29.4]}}
        accepted=client.publish_map_link(pid,web,body); self.mode('follow'); self.until(lambda:self.link.sources.findData(web)>0)
        self.choose(web); self.until(lambda:self.link.last_seq==1); self.assertEqual(self.link.last_area,tuple(accepted['wgs84_extent']))
        self.assertGreater(self.canvas.center().x(),300000); self.assertGreater(self.canvas.center().y(),3000000)
        self.assertEqual(native.selectedFeatureIds(),[ids[0]]); self.assertFalse(native.isEditable()); self.assertIs(self.iface.activeLayer(),native)
        self.assertEqual([r['session_id'] for r in client.map_links(pid)],[web])
        client.close_map_link(pid,web); self.link.discover(); self.until(lambda:self.link.mode=='off')
        final=client.project(pid); self.assertEqual(final,public)  # includes timestamps, persisted camera, workspace, layers and revision
        self.assertEqual(client.desktop_sessions(pid),[])
        print(f'QGIS 3.40 link: source {src["view"]["crs"]} -> {src["wgs84_extent"]}; selection {focus["wgs84_extent"]}; returned camera EPSG:32650; revision {public["revision"]} -> {final["revision"]}; no echo/feature edit')


if __name__=='__main__':
    unittest.main()
