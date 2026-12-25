"""Opt-in packaged QGIS end-to-end check against a fresh, disposable local Web/GIS service.

Start an isolated GeoSpace state directory, then use the Python belonging to QGIS:
  GEOSPACE_QGIS_E2E_ORIGIN=http://127.0.0.1:18780 \
  GEOSPACE_QGIS_E2E_ZIP=/path/to/geospace-qgis-0.2.2.zip \
  QT_QPA_PLATFORM=offscreen /usr/bin/python3 integrations/desktop/tests/test_qgis_live.py

Creates a synthetic test project. Never run against a real user's data directory.
Uses real Qt/QGIS classes and Processing registry with a small iface harness, not the full QGIS GUI.
"""
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
import tempfile
import time
import unittest
import uuid
import zipfile
from unittest.mock import patch

ORIGIN = os.environ.get('GEOSPACE_QGIS_E2E_ORIGIN')
PACKAGE = os.environ.get('GEOSPACE_QGIS_E2E_ZIP')
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')


@unittest.skipUnless(ORIGIN and PACKAGE, 'requires an explicitly disposable service and built plugin ZIP')
class PackagedQGISLive(unittest.TestCase):
    def test_opt_in_selection_and_native_vector_raster(self):
        from osgeo import gdal, osr
        import numpy as np
        from qgis.PyQt.QtCore import QCoreApplication, QEvent, QVariant
        from qgis.core import (QgsApplication, QgsFeature, QgsField, QgsGeometry, QgsPointXY, QgsProcessingContext,
                               QgsProcessingFeedback, QgsProcessingUtils, QgsProject, QgsRectangle, QgsVectorLayer,
                               QgsWkbTypes)
        from test_qgis_interop import Iface

        with tempfile.TemporaryDirectory(prefix='geospace-qgis-test-') as directory, patch.object(Path,'home',return_value=Path(directory)):
            root=Path(directory)
            # Intentionally install only the plugin's required sources under its package.
            with zipfile.ZipFile(PACKAGE) as archive:
                for item in archive.infolist():
                    path=PurePosixPath(item.filename)
                    if not path.parts or path.parts[0]!='geospace' or '..' in path.parts or '\\' in item.filename:
                        self.fail('unexpected plugin ZIP member')
                    if path.suffix not in ('.py','.txt'):continue
                    target=root.joinpath(*path.parts);target.parent.mkdir(parents=True,exist_ok=True)
                    with archive.open(item) as source,target.open('xb') as dest:shutil.copyfileobj(source,dest)
            # Keep this as a separate process if an unrelated QGIS plugin with this ID is already loaded.
            self.assertNotIn('geospace',sys.modules,'run this opt-in test script standalone')
            sys.path.insert(0,str(root))
            try:
                from geospace import classFactory
                from geospace.geospace_desktop import Client
                QgsApplication.setPrefixPath(os.environ.get('QGIS_PREFIX_PATH','/usr'),True)
                type(self).app=app=QgsApplication.instance() or QgsApplication([],True)
                app.initQgis()
                iface=Iface();plugin=classFactory(iface);plugin.initGui();plugin.show()
                client=Client(ORIGIN,timeout=15)
                def until(query):
                    end=time.monotonic()+30
                    while time.monotonic()<end:
                        app.processEvents()
                        value=query()
                        if value:return value
                        time.sleep(.04)
                    self.fail('native timeout: '+plugin.status.text())
                def process(algorithm, parameters):
                    ctx=QgsProcessingContext();ctx.setProject(QgsProject.instance())
                    feedback=QgsProcessingFeedback()
                    alg=QgsApplication.processingRegistry().algorithmById('geospace:'+algorithm)
                    self.assertIsNotNone(alg)
                    output,ok=alg.run(parameters,ctx,feedback)
                    self.assertTrue(ok,feedback.textLog())
                    return output,ctx
                def saved(layer,tool,params):
                    graph={'version':1,'name':'Synthetic '+tool,'nodes':[
                        {'id':'i','kind':'input','layer_id':layer['id']},
                        {'id':'tool','kind':'tool','tool_id':tool,'parameters':params},
                        {'id':'out','kind':'output','label':'Synthetic result'}],
                        'edges':[{'id':'a','source':'i','target':'tool','target_port':'source'},
                                 {'id':'b','source':'tool','target':'out','target_port':'source'}]}
                    return client.api('POST',f'/v1/projects/{pid}/models',{'graph':graph})
                def native_run(layer,tool,params,kind,destination):
                    model=saved(layer,tool,params)
                    base={'ENDPOINT':ORIGIN,'PROJECT_ID':pid,'MODEL_ID':model['id'],'REVISION':model['revision']}
                    review,_=process('review_saved_model',base)
                    self.assertEqual(json.loads(review['OUTPUT_NODES']),['out'])
                    return process(f'run_saved_{kind}_model',{**base,'INPUT_BINDINGS':review['INPUT_BINDINGS'],
                        'OUTPUT_NODE':'out','REVIEWED':True,'OUTPUT':destination})
                try:
                    self.assertEqual(client.projects(),[], 'use a NEW empty disposable state directory')
                    pid=client.create_project('QGIS live smoke '+uuid.uuid4().hex[:8])['id']
                    plugin.url.setText(ORIGIN);plugin.connect();until(lambda:plugin.pid==pid)
                    native=QgsVectorLayer('Point?crs=EPSG:4326','Synthetic facilities','memory')
                    native.dataProvider().addAttributes([QgsField('n',QVariant.Int)]);native.updateFields()
                    points=[]
                    for i in range(6):
                        point=QgsFeature(native.fields());point['n']=i
                        point.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(115.95+.01*i,29.3+.01*i)))
                        points.append(point)
                    native.dataProvider().addFeatures(points);native.updateExtents()
                    QgsProject.instance().addMapLayer(native);iface.set_layer(native)
                    iface.canvas.setExtent(QgsRectangle(115,29,117,31))
                    ids=[f.id() for f in native.getFeatures()];native.selectByIds([ids[0],ids[2]])
                    self.assertFalse(client.desktop_sessions(pid));plugin.share.setChecked(True)
                    live=until(lambda:client.desktop_sessions(pid))[0]
                    self.assertEqual((live['active_layer']['feature_count'],live['active_layer']['selected_count']),(6,2))
                    ctxt=client.api('GET',f'/v1/projects/{pid}/context?detail=summary')
                    self.assertEqual(ctxt['desktop_sessions'][0]['session_id'],live['session_id'])
                    native.removeSelection();until(lambda:client.desktop_sessions(pid)[0]['active_layer']['selected_count']==0)
                    plugin.upload(True);self.assertFalse(client.project(pid)['layers'])
                    native.selectByIds([ids[0],ids[2]]);plugin.upload(True)
                    layer=until(lambda:client.project(pid)['layers'])[0]
                    plugin.auto.setChecked(True);until(lambda:plugin.baseline is not None)
                    extent=iface.canvas.extent().toString(7)
                    out,ctx=native_run(layer,'vector.buffer',{'distance':100,'unit':'m','dissolve':False},'vector','memory:')
                    geom=QgsProcessingUtils.mapLayerFromString(out['OUTPUT'],ctx)
                    self.assertEqual(geom.geometryType(),QgsWkbTypes.PolygonGeometry)
                    self.assertEqual(sorted(f['n'] for f in geom.getFeatures()),[0,2])
                    def loaded():return [l for l in QgsProject.instance().mapLayers().values() if l.customProperty('geospace/identity')]
                    until(lambda:len(loaded())==1)
                    self.assertEqual(iface.canvas.extent().toString(7),extent);self.assertTrue(loaded()[0].readOnly())
                    plugin.check_outputs();until(lambda:not plugin.monitoring);self.assertEqual(len(loaded()),1)
                    iface.set_layer(loaded()[0]);until(lambda:client.desktop_sessions(pid)[0]['binding_state']=='matched')
                    path=root/'source.tif';ds=gdal.GetDriverByName('GTiff').Create(str(path),8,6,1,gdal.GDT_Float32)
                    crs=osr.SpatialReference();crs.ImportFromEPSG(32650);ds.SetProjection(crs.ExportToWkt())
                    grid=(430000,80,0,3240000,0,-80);ds.SetGeoTransform(grid)
                    values=np.tile(np.array([-1,-.9,-.8,-.7,.6,.7,.8,.9],dtype='float32'),(6,1))
                    values[0,0]=-9999;band=ds.GetRasterBand(1);band.SetNoDataValue(-9999);band.WriteArray(values)
                    ds.FlushCache();band=None;ds=None
                    client.import_file(pid,path,'Synthetic raster')
                    raster=next(x for x in client.project(pid)['layers'] if x['name']=='Synthetic raster')
                    out,rctx=native_run(raster,'raster.otsu',{},'raster',str(root/'mask.tif'))
                    mask=gdal.Open(out['OUTPUT']);valid=mask.GetRasterBand(1).GetMaskBand().ReadAsArray()!=0
                    self.assertEqual((mask.RasterXSize,mask.RasterYSize),(8,6));self.assertEqual(mask.GetGeoTransform(),grid)
                    self.assertEqual((int(valid.sum()),int((mask.ReadAsArray()[valid]==1).sum())),(47,24))
                    until(lambda:len(loaded())==2)
                    plugin.share.setChecked(False);until(lambda:not client.desktop_sessions(pid));plugin.auto.setChecked(False)
                finally:
                    # Fully detach canvas render jobs, deferred Qt children and provider while
                    # QgsApplication still owns the GDAL/OGR runtime. Keep the application
                    # alive until the test frame releases its native datasets and contexts.
                    plugin.unload();iface.set_layer(None);iface.canvas.stopRendering()
                    QgsProject.instance().clear();iface.window.close();iface.window.deleteLater()
                    app.processEvents();QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
                    app.processEvents()
                    self.assertIsNone(QgsApplication.processingRegistry().providerById('geospace'))
            finally:
                sys.path.remove(str(root))


if __name__=='__main__': unittest.main()
