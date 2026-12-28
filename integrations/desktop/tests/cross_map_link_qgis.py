"""Private child fixture for smoke_map_link_cross.py; do not run on user projects."""
import os,sys,json,time
from pathlib import Path
from qgis.PyQt.QtCore import QVariant
from qgis.core import (QgsApplication,QgsVectorLayer,QgsField,QgsFeature,QgsGeometry,QgsPointXY,
                       QgsProject,QgsRectangle,QgsCoordinateReferenceSystem,QgsCoordinateTransform)
from test_qgis_interop import Iface
from geospace import classFactory
from geospace.geospace_desktop import Client
root=Path(os.environ['CROSS_ROOT']);origin=os.environ['CROSS_ORIGIN'];pid=os.environ['CROSS_PROJECT']
app=QgsApplication([],True);app.setPrefixPath(os.environ.get('QGIS_PREFIX_PATH','/usr'),True);app.initQgis()
iface=Iface();plugin=classFactory(iface);plugin.initGui();plugin.show()
client=Client(origin,timeout=10)
plugin.url.setText(origin);plugin.connect()
def until(check,seconds=35):
 deadline=time.monotonic()+seconds
 while time.monotonic()<deadline:
  app.processEvents();v=check()
  if v:return v
  time.sleep(.04)
 raise AssertionError('Timed out: '+plugin.status.text())
until(lambda:plugin.pid==pid)
layer=QgsVectorLayer('Point?crs=EPSG:4326','Synthetic focus points','memory')
layer.dataProvider().addAttributes([QgsField('n',QVariant.Int)]);layer.updateFields()
pts=[]
for i in range(6):
 f=QgsFeature(layer.fields());f['n']=i
 f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(116.11+i*.01,29.2+i*.01)));pts.append(f)
layer.dataProvider().addFeatures(pts);layer.updateExtents()
QgsProject.instance().addMapLayer(layer);iface.set_layer(layer)
iface.canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:32650'))
crs=iface.canvas.mapSettings().destinationCrs()
to_project=QgsCoordinateTransform(QgsCoordinateReferenceSystem('EPSG:4326'),crs,QgsProject.instance())
to_geo=QgsCoordinateTransform(crs,QgsCoordinateReferenceSystem('EPSG:4326'),QgsProject.instance())
iface.canvas.setExtent(to_project.transformBoundingBox(QgsRectangle(116.08,29.15,116.27,29.38)));iface.canvas.refresh()
ids=[f.id() for f in layer.getFeatures()];layer.selectByIds([ids[0],ids[2]])
ml=plugin.map_link
def mode(v):ml.mode_box.setCurrentIndex(ml.mode_box.findData(v))
def dump(cmd=0,err=None):
 area=to_geo.transformBoundingBox(iface.canvas.extent())
 value={'command':cmd,'error':err,'mode':ml.mode_box.currentData(),'selected':layer.selectedFeatureCount(),'note':ml.note.text(),
        'target':ml.target,'last_seq':ml.last_seq,'last_area':ml.last_area,
        'driver_sid':ml.driver.sid if ml.driver else None,'extent_wgs84':[area.xMinimum(),area.yMinimum(),area.xMaximum(),area.yMaximum()]}
 tmp=root/'state.tmp';tmp.write_text(json.dumps(value,ensure_ascii=False));tmp.replace(root/'qgis-state.json')
mode('drive')
last=0
for _ in range(4000):
 app.processEvents()
 cmdpath=root/'command.json'
 if cmdpath.exists():
  cmd=json.loads(cmdpath.read_text())
  if cmd['seq']>last:
   last=cmd['seq'];err=None
   try:
    action=cmd['action']
    if action=='focus':ml.focus.click()
    elif action=='resume':ml.resume.click()
    elif action=='follow':
     mode('follow')
     until(lambda:ml.sources.findData(cmd['sid'])>=0)
     i=ml.sources.findData(cmd['sid']);ml.sources.setCurrentIndex(i);ml.sources.activated.emit(i)
    elif action=='off':mode('off')
    elif action=='exit':break
    else:raise ValueError(action)
   except Exception as exc:err=str(exc)
   dump(last,err)
 dump(last)
 time.sleep(.075)
mode('off');plugin.unload();QgsProject.instance().clear()
print('QGIS harness closed',flush=True)
os._exit(0)
