"""Real Qt/QGIS host objects. Portable suite skips when PyQGIS is not installed."""
import atexit
import gc
import importlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from qgis.PyQt.QtCore import QObject, pyqtSignal, QVariant
    from qgis.PyQt.QtWidgets import QMainWindow
    from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsFeature,
                           QgsField, QgsGeometry, QgsPointXY, QgsProcessingContext,
                           QgsProcessingFeedback, QgsProcessingUtils, QgsProject,
                           QgsRectangle, QgsVectorLayer, QgsWkbTypes)
    from qgis.gui import QgsMapCanvas
except ImportError:
    QgsApplication = None

ROOT = Path(__file__).resolve().parents[3]


def flush_qt_deletes(app):
    from qgis.PyQt.QtCore import QCoreApplication, QEvent
    deferred = QEvent.DeferredDelete if hasattr(QEvent, 'DeferredDelete') else QEvent.Type.DeferredDelete
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, deferred)
    app.processEvents()


def qgis_test_app():
    """Share one application across suites. Only stop a test-owned runtime."""
    existing = QgsApplication.instance()
    if existing is not None:
        return existing
    QgsApplication.setPrefixPath(os.getenv('QGIS_PREFIX_PATH', '/usr'), True)
    app = QgsApplication([], True)
    app.initQgis()

    @atexit.register
    def shutdown():
        # Unittest has released per-test canvases and processing contexts.
        # Delete remaining Qt children while the QGIS providers still exist.
        flush_qt_deletes(app)
        gc.collect()
        flush_qt_deletes(app)
        app.exitQgis()

    return app


def stage_plugin(folder):
    dest = Path(folder) / 'geospace'
    shutil.copytree(ROOT / 'integrations/qgis/geospace', dest,
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    shutil.copytree(ROOT / 'integrations/desktop/geospace_desktop', dest / 'geospace_desktop',
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    return dest


if QgsApplication:
    class Iface(QObject):
        currentLayerChanged = pyqtSignal(object)
        def __init__(self):
            super().__init__()
            self.window, self.canvas, self.layer = QMainWindow(), QgsMapCanvas(), None
            self.window.setCentralWidget(self.canvas)
            self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:4326'))
            self.window.show()
        def activeLayer(self): return self.layer
        def mapCanvas(self): return self.canvas
        def mainWindow(self): return self.window
        def addDockWidget(self, area, dock): self.window.addDockWidget(area, dock)
        def removeDockWidget(self, dock): self.window.removeDockWidget(dock)
        def addPluginToMenu(self, *args): pass
        def removePluginMenu(self, *args): pass
        def addToolBarIcon(self, *args): pass
        def removeToolBarIcon(self, *args): pass
        def set_layer(self, layer):
            self.layer = layer
            self.canvas.setLayers([layer] if layer else [])
            self.currentLayerChanged.emit(layer)


class Recorder:
    """HTTP boundary only is replaced; QGIS/Qt, signals, feature sinks/renderer are real."""
    origin = 'http://127.0.0.1:18780'
    def __init__(self):
        self.published, self.closed, self.rows, self.downloads = [], [], [], 0
    def snapshot(self, pid): return {'status':'idle','messages':[]}
    def project(self, pid): return {'id':pid,'layers':self.rows}
    def publish_desktop_context(self, pid, sid, value):
        self.published.append((pid, sid, value))
        return {'binding_state':'unbound'}
    def close_desktop_session(self, pid, sid): self.closed.append((pid,sid))
    def completed_outputs(self, pid): return list(self.rows)
    def download_layer(self, pid, layer, root):
        self.downloads += 1
        filename = Path(root) / 'result.geojson'
        filename.write_text(json.dumps({'type':'FeatureCollection','features':[
            {'type':'Feature','geometry':{'type':'Point','coordinates':[8,12]},'properties':{'n':i}}
            for i in [1,2]]}))
        return filename

def output(n):
    return {'id':'layer-'+str(n),'project_id':'p','name':'成果'+str(n),
            'resource':{'kind':'artifact','id':'artifact-'+str(n),'version':'sha256:'+str(n)*64},
            'style':{'opacity':0.75,'color':'#2266cc'}}


@unittest.skipUnless(QgsApplication, 'requires QGIS host Python')
class QGISInterop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        stage_plugin(cls.folder.name)
        sys.path.insert(0, cls.folder.name)
        cls.app = qgis_test_app()
        cls.module = importlib.import_module('geospace.plugin')
        cls.processing = importlib.import_module('geospace.processing_provider')

    @classmethod
    def tearDownClass(cls):
        sys.path.remove(cls.folder.name)
        cls.folder.cleanup()

    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.homepatch = patch.object(Path, 'home', return_value=Path(self.home.name))
        self.homepatch.start()
        self.iface = Iface()
        self.plugin = self.module.GeoSpacePlugin(self.iface)
        self.plugin.initGui()
        self.plugin.show()
        self.client = Recorder()
        self.plugin.select_project(self.client, 'p')
        self.pump(.04)

    def tearDown(self):
        self.plugin.unload()
        self.pump(.04)
        QgsProject.instance().clear()
        self.iface.window.close()
        self.iface.window.deleteLater()
        self.pump(.04)
        self.homepatch.stop()
        self.home.cleanup()

    def pump(self, duration):
        until = time.monotonic() + duration
        while time.monotonic() < until:
            self.app.processEvents()
            time.sleep(.005)

    def expect(self, check, timeout=4):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            self.app.processEvents()
            if check(): return
            time.sleep(.01)
        self.fail('timed out waiting for host state: '+self.plugin.status.text())

    def test_native_mcp_session_and_journal(self):
        from qgis.core import QgsLayoutItemMap
        from geospace.journal import build, check
        from geospace.bridge import Bridge
        layer = QgsVectorLayer('Polygon?crs=EPSG:4326', 'Test', 'memory')
        QgsProject.instance().addMapLayer(layer)
        self.iface.set_layer(layer)
        # Construct without a socket to exercise the same dispatch path in sandboxed CI.
        bridge = Bridge.__new__(Bridge)
        bridge.plugin, bridge.sid = self.plugin, uuid.uuid4().hex
        args = dict(session=bridge.sid, project_id='p', layer_id=layer.id())
        with self.assertRaisesRegex(ValueError, 'session changed'):
            bridge.run(dict(args, action='layers', session='expired'), None)
        with self.assertRaisesRegex(ValueError, 'Empty selection'):
            bridge.run(dict(args, action='snapshot'), None)
        with self.assertRaisesRegex(ValueError, 'Unknown feature'):
            bridge.run(dict(args, action='select', ids=['888']), None)
        panel = dict(layer_id=layer.id())
        spec = dict(name='Test', panels=[panel]*6, extent=[115,28,116,29],
                    width=180, height=235, legend=False)
        layout = build(QgsProject.instance(), spec)
        maps = [x for x in layout.items() if isinstance(x,QgsLayoutItemMap)]
        self.assertEqual(len(maps),6)
        self.assertTrue(check(layout)['ok'])
        layout.itemById('Scale a').setPos(maps[0].pos())
        self.assertFalse(check(layout)['ok'])

    def test_opt_in_selection_scope_privacy_and_native_project_close(self):
        layer = QgsVectorLayer('Point?crs=EPSG:4326', '/private/source.TIF', 'memory')
        layer.dataProvider().addAttributes([QgsField('population', QVariant.Int), QgsField('https://hidden', QVariant.String)])
        layer.updateFields()
        feats = []
        for i in range(3):
            f = QgsFeature(layer.fields())
            f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(110+i,28+i)))
            f.setAttributes([i,'never-send-this-value'])
            feats.append(f)
        layer.dataProvider().addFeatures(feats)
        QgsProject.instance().addMapLayer(layer)
        self.iface.set_layer(layer)
        self.iface.canvas.setExtent(QgsRectangle(109,27,114,31))
        layer.selectByIds([next(layer.getFeatures()).id()])
        self.pump(.4)
        self.assertFalse(self.client.published)
        self.plugin.share.setChecked(True)
        self.expect(lambda: self.client.published)
        pid, sid, body = self.client.published[-1]
        self.assertEqual((pid,uuid.UUID(sid).version),('p',4))
        active = body['active_layer']
        self.assertEqual((active['feature_count'],active['selected_count'],active['kind']),(3,1,'vector'))
        self.assertEqual(active['name'],'活动图层')
        self.assertEqual([f['name'] for f in active['fields']],['population'])
        self.assertEqual(body['view']['crs'],'EPSG:4326')
        self.assertNotIn('secret',json.dumps(body))
        for private in ['never-send-this-value','private/source', 'https://hidden']:
            self.assertNotIn(private,json.dumps(body))
        layer.removeSelection()
        self.iface.canvas.setExtent(QgsRectangle(100,20,101,21))
        self.expect(lambda: any(b['active_layer']['selected_count']==0 for _,_,b in self.client.published))
        self.assertGreater(self.client.published[-1][2]['sequence'], body['sequence'])
        self.plugin.native_project_changed()
        self.expect(lambda: ('p',sid) in self.client.closed)
        self.assertFalse(self.plugin.share.isChecked())

    def test_old_and_new_outputs_dedup_style_no_view_move_switch(self):
        self.client.rows = [output(1)]
        self.iface.canvas.setExtent(QgsRectangle(0,0,3,3))
        self.plugin.auto.setChecked(True)
        self.expect(lambda: self.plugin.baseline is not None)
        self.assertEqual(self.client.downloads,0)
        before = self.iface.canvas.extent().toString(8)
        self.client.rows.append(output(2))
        self.plugin.check_outputs()
        self.expect(lambda: len(QgsProject.instance().mapLayers()) == 1)
        native = next(iter(QgsProject.instance().mapLayers().values()))
        self.assertEqual(native.featureCount(), 2)
        self.assertTrue(native.readOnly())
        self.assertEqual(native.customProperty('geospace/layer'),'layer-2')
        self.assertAlmostEqual(native.opacity(),.75,places=2)
        self.assertEqual(native.renderer().symbol().color().name(),'#2266cc')
        self.assertEqual(before,self.iface.canvas.extent().toString(8))
        self.plugin.check_outputs()
        self.pump(.15)
        self.assertEqual(self.client.downloads,1)
        self.plugin.select_project(self.client,'other')
        self.assertFalse(self.plugin.auto.isChecked())
        self.assertFalse(self.plugin.share.isChecked())

    def test_registration_validation_and_real_vector_processing_sink(self):
        ids = {'geospace:review_saved_model','geospace:run_saved_vector_model','geospace:run_saved_raster_model'}
        reg = QgsApplication.processingRegistry()
        self.assertTrue(all(reg.algorithmById(i) for i in ids))
        recorder = self.client
        model = {'id':'model','revision':1,'graph':{'name':'测试模型','nodes':[{'id':'out','kind':'output'},{'id':'buffer','kind':'tool','tool_id':'vector.buffer'}],
                                                       'edges':[{'source':'buffer','target':'out','target_port':'source'}]}}
        bindings = {'input':{'kind':'dataset','id':'d','version':'sha256:'+'1'*64}}
        class Models(Recorder):
            def api(self,*_): return {'tools':[{'id':'vector.buffer','output_type':'vector'}]}
            def model(self,*_): return model
            def model_input_bindings(self,*_): return bindings
            def link(self,*_): return self.origin
            def run_saved_model(self,*_,expected_inputs,cancelled):
                if expected_inputs != bindings: raise self_processing.DesktopError('input mismatch')
                return {'status':'succeeded','id':'run-1'}
            def result_layer(self,*_,output_node_id):
                assert output_node_id=='out'
                return output(2)
        self_processing=self.processing
        context=QgsProcessingContext();context.setProject(QgsProject.instance())
        feedback=QgsProcessingFeedback()
        params={'ENDPOINT':recorder.origin,'PROJECT_ID':'p','MODEL_ID':'model','REVISION':1}
        with patch.object(self.processing,'Client',lambda _:Models()):
            review,ok=reg.algorithmById('geospace:review_saved_model').run(params,context,feedback)
            self.assertTrue(ok);self.assertEqual(json.loads(review['INPUT_BINDINGS']),bindings)
            alg=reg.algorithmById('geospace:run_saved_vector_model')
            p={**params,'OUTPUT_NODE':'out','INPUT_BINDINGS':review['INPUT_BINDINGS'],'OUTPUT':'memory:'}
            _,ok=alg.run({**p,'REVIEWED':False},context,feedback)
            self.assertFalse(ok)
            # A typed output must reject both an existing target and a tool kind
            # mismatch without submitting another model execution.
            existing = Path(self.home.name) / 'untouched.gpkg'; existing.write_bytes(b'unchanged')
            _,ok=alg.run({**p,'REVIEWED':True,'OUTPUT':str(existing)},context,feedback)
            self.assertFalse(ok); self.assertEqual(existing.read_bytes(), b'unchanged')
            wrong=reg.algorithmById('geospace:run_saved_raster_model')
            _,ok=wrong.run({**p,'REVIEWED':True,'OUTPUT':str(Path(self.home.name)/'bad.tif')},context,feedback)
            self.assertFalse(ok)
            out,ok=alg.run({**p,'REVIEWED':True},context,feedback)
            self.assertTrue(ok,feedback.textLog())
            native=QgsProcessingUtils.mapLayerFromString(out['OUTPUT'],context)
            self.assertEqual(native.featureCount(),2);self.assertEqual(out['RUN_ID'],'run-1')
            self.assertEqual(native.crs().authid(),'EPSG:4326')
            gpkg = Path(self.home.name) / 'new-result.gpkg'
            on_disk,ok=alg.run({**p,'REVIEWED':True,'OUTPUT':str(gpkg)},context,feedback)
            self.assertTrue(ok,feedback.textLog())
            odb=QgsVectorLayer(on_disk['OUTPUT'],'disk output','ogr')
            self.assertTrue(odb.isValid()); self.assertEqual(odb.featureCount(),2)
            self.assertEqual(sorted(x['n'] for x in odb.getFeatures()),[1,2])

    def test_cancelled_file_transfer_cleans_only_new_output(self):
        src=Path(self.home.name)/'source.tif'
        dest=Path(self.home.name)/'new.tif'
        src.write_bytes(b'II'+b'x'*(2*1024*1024))
        class Cancel:
            def __init__(self): self.calls=0
            def isCanceled(self):
                self.calls+=1
                return self.calls>=2
        copy=self.processing.RunSavedModel.copy_new_file
        with self.assertRaises(self.processing.DesktopError):
            copy(src,dest,Cancel())
        self.assertFalse(dest.exists()); self.assertTrue(src.exists())
        dest.write_bytes(b'existing')
        with self.assertRaises(FileExistsError): copy(src,dest,Cancel())
        self.assertEqual(dest.read_bytes(),b'existing')



if __name__ == '__main__': unittest.main()
