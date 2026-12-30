"""Opt-in per-project local socket. Only the GUI thread touches QGIS objects."""
import json
import os
from pathlib import Path
import re
import tempfile
import uuid

from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtNetwork import QLocalServer
from qgis.core import (QgsProject, QgsVectorLayer, QgsSymbol, QgsSingleSymbolRenderer,
                       QgsCategorizedSymbolRenderer, QgsRendererCategory, QgsPalLayerSettings,
                       QgsVectorLayerSimpleLabeling, QgsTextFormat, QgsTextBufferSettings,
                       QgsFeatureRequest, QgsVectorFileWriter, QgsRasterLayer, QgsMapRendererParallelJob, QgsRectangle)
from .desktop_context import label, read_context
from .journal import layout_command, image_bytes


def color(value):
    if not re.fullmatch('#[0-9A-Fa-f]{6}', value):
        raise ValueError('Use #RRGGBB colors')
    return QColor(value)


def apply_style(layer, args):
    if not isinstance(layer, QgsVectorLayer):
        raise ValueError('Select a vector layer')
    field = args.get('field')
    if field and layer.fields().indexOf(field) < 0:
        raise ValueError('Unknown field')
    if args['action'] == 'label':
        if not field:
            layer.setLabelsEnabled(False)
        else:
            settings = QgsPalLayerSettings()
            settings.fieldName = field
            settings.isExpression = False
            fmt = QgsTextFormat()
            fmt.setSize(max(5, min(32, float(args.get('size', 8)))))
            fmt.setColor(color(args.get('color','#182736')))
            halo = QgsTextBufferSettings()
            halo.setEnabled(True)
            halo.setSize(.7)
            halo.setColor(QColor('white'))
            fmt.setBuffer(halo)
            settings.setFormat(fmt)
            layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
            layer.setLabelsEnabled(True)
    else:
        def symbol(hex_value):
            sym = QgsSymbol.defaultSymbol(layer.geometryType())
            sym.setColor(color(hex_value))
            if hasattr(sym.symbolLayer(0),'setStrokeColor'):
                sym.symbolLayer(0).setStrokeColor(color(hex_value))
                sym.symbolLayer(0).setStrokeWidth(.04)
            return sym
        if field:
            items = args.get('categories', [])
            if not 1 <= len(items) <= 50 or len({str(i['value']) for i in items}) != len(items):
                raise ValueError('Supply 1–50 unique category values')
            cats = [QgsRendererCategory(i['value'], symbol(i['color']), label(i.get('label',i['value']),str(i['value']))) for i in items]
            cats.append(QgsRendererCategory(None, symbol('#e3e8ed'), '其他'))
            renderer = QgsCategorizedSymbolRenderer(field, cats)
        else:
            renderer = QgsSingleSymbolRenderer(symbol(args['color']))
        layer.setRenderer(renderer)
    layer.triggerRepaint()
    QgsProject.instance().setDirty(True)


class Bridge:
    def __init__(self, plugin):
        self.plugin = plugin
        self.sid = uuid.uuid4().hex
        self.server = QLocalServer(plugin.iface.mainWindow())
        self.sockets = set()
        self.layouts = {}
        root = Path.home()/'.geospace'/'qgis-mcp'
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name!='posix':
            raise ValueError('This QGIS MCP bridge requires a Unix local socket')
        if root.is_symlink() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
            raise ValueError('QGIS MCP requires a private directory (0700)')
        self.server.newConnection.connect(self.accept)
        if not self.server.listen(str(root/self.sid)):
            raise ValueError(self.server.errorString())

    def close(self):
        self.server.close()
        for socket in list(self.sockets):
            socket.abort()
        self.server.deleteLater()

    def accept(self):
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            self.sockets.add(socket)
            socket.disconnected.connect(lambda s=socket:self.release(s))
            socket.readyRead.connect(lambda s=socket:self.receive(s))
            timer = QTimer(socket)
            timer.setSingleShot(True)
            timer.timeout.connect(socket.abort)
            timer.start(90000)
            self.receive(socket)

    def release(self,socket):
        self.sockets.discard(socket)
        socket.deleteLater()

    def receive(self,socket):
        if socket not in self.sockets or socket.property('started'):
            return
        if socket.bytesAvailable() > 65536:
            socket.abort()
            return
        if not socket.canReadLine():
            return
        socket.setProperty('started', True)

        def reply(result):
            if socket in self.sockets:
                socket.write(json.dumps(result,ensure_ascii=False).encode()+b'\n')
                socket.disconnectFromServer()

        try:
            args = json.loads(bytes(socket.readLine()))
            result = self.run(args,reply)
            if result is not None:
                reply(result)
        except Exception as exc:
            reply({'error':str(exc)[:500]})

    def run(self,a,reply):
        p = self.plugin
        iface, pid, client = p.iface, p.pid, p.client
        project = QgsProject.instance()
        canvas = iface.mapCanvas()
        op = a['action']
        if op == 'status':
            return dict(session=self.sid,project_id=pid,web_url=client.origin,
                        project=label(project.title(),'QGIS'),**read_context(iface,pid,self.sid,client.origin))
        if a.get('session') != self.sid or a.get('project_id') != pid:
            raise ValueError('QGIS project/session changed')
        if op == 'scene':
            from .scene_sync import sync
            if a.get('web_url')!=client.origin:
                raise ValueError('Web origin mismatch')
            def lookup_scene():
                return client.project(pid),client.api('GET','/v1/projects/'+pid+'/map-state')
            def loaded_scene(pair):
                try:
                    if not self.server.isListening() or p.pid!=pid or p.client!=client or project!=QgsProject.instance():
                        raise ValueError('QGIS binding changed')
                    if a.get('apply') is True and a.get('revision')!=pair[0]['revision']:
                        raise ValueError('Preview the latest revision before applying')
                    reply(sync(project,client.origin,*pair,a.get('apply') is True))
                except Exception as error:
                    reply({'error':str(error)[:500]})
            p.job(lookup_scene,loaded_scene,lambda _:reply({'error':'Cannot load project scene'}))
            return
        if op == 'link':
            link = p.map_link
            mode = a.get('mode')
            if mode is not None:
                if mode not in ('off','drive','follow'):
                    raise ValueError('Choose off, drive or follow')
                link.mode_box.setCurrentIndex(link.mode_box.findData(mode))
            if 'source_id' in a:
                index = link.sources.findData(a['source_id'])
                if link.mode!='follow' or index<1:
                    raise ValueError('Enter follow mode first and query available sources')
                link.sources.setCurrentIndex(index)
                link.choose_source(index)
            return dict(mode=link.mode,sources=link.hosts,target=link.target)
        if op == 'layers':
            return {'layers':[dict(id=l.id(),name=label(l.name(),'Layer'),crs=l.crs().authid(),
                     bound=l.customProperty('geospace/project','')==pid and l.customProperty('geospace/origin','')==client.origin,
                     version=l.customProperty('geospace/version',''),
                     result_id=l.customProperty('geospace/layer',''),visible=node.isVisible(),active=iface.activeLayer()==l,
                     fields=[f.name() for f in l.fields()][:128] if isinstance(l,QgsVectorLayer) else [],
                     selected=l.selectedFeatureCount() if isinstance(l,QgsVectorLayer) else None)
                     for node in project.layerTreeRoot().findLayers() if (l:=node.layer())]}
        if op == 'results':
            layer_id = a['layer_id']
            def lookup():
                return next(x for x in client.project(pid)['layers'] if x['id']==layer_id and
                            x['resource']['version']==a['version'])
            def load(item):
                if self.server.isListening():
                    p.fetch_layer(item)
                    reply({'queued':True,'layer_id':layer_id})
            p.job(lookup,load,lambda _:reply({'error':'Missing layer or version mismatch'}))
            return
        if op == 'render':
            job = QgsMapRendererParallelJob(canvas.mapSettings())
            job.setParent(self.server)
            job.finished.connect(lambda:reply(image_bytes(job.renderedImage())))
            job.finished.connect(job.deleteLater)
            job.start()
            return
        if op == 'layout':
            return layout_command(self, a)
        if op == 'follow':
            if not isinstance(a['enabled'],bool):
                raise ValueError('Expected boolean enabled')
            p.auto.setChecked(a['enabled'])
            return {'auto_reload':p.auto.isChecked()}
        if op == 'zoom' and 'extent' in a:
            x,y,r,t = a['extent']
            if not x<r or not y<t:
                raise ValueError('Invalid canvas extent')
            canvas.setExtent(QgsRectangle(x,y,r,t))
            canvas.refresh()
            return {'zoomed':True}
        layer = project.mapLayer(a['layer_id'])
        if layer is None:
            raise ValueError('Unknown native layer ID')
        if op == 'select':
            if not isinstance(layer,QgsVectorLayer) or not isinstance(a['ids'],list) or len(a['ids'])>500:
                raise ValueError('Use up to 500 vector feature IDs')
            ids = {int(i) for i in a['ids']}
            if ids and {f.id() for f in layer.getFeatures(QgsFeatureRequest().setFilterFids(list(ids)))} != ids:
                raise ValueError('Unknown feature ID')
            layer.selectByIds(list(ids))
            return {'count':layer.selectedFeatureCount()}
        if op == 'selection':
            if not isinstance(layer,QgsVectorLayer):
                raise ValueError('Vector layer required')
            ids = layer.selectedFeatureIds()
            return {'count':len(ids),'ids':[str(i) for i in ids[:500]],'truncated':len(ids)>500}
        if op == 'snapshot':
            return self.snapshot(layer,a,reply)
        if op == 'zoom':
            iface.setActiveLayer(layer)
            iface.zoomToActiveLayer()
        elif op == 'visibility':
            if not isinstance(a['visible'],bool):
                raise ValueError('Expected boolean visible')
            project.layerTreeRoot().findLayer(layer.id()).setItemVisibilityChecked(a['visible'])
        elif op=='style' and a.get('copy_from'):
            source = project.mapLayer(a['copy_from'])
            if not isinstance(layer,QgsVectorLayer) or not isinstance(source,QgsVectorLayer) or source.geometryType()!=layer.geometryType():
                raise ValueError('Matching vector geometry types required')
            renderer = source.renderer()
            if not isinstance(renderer,QgsCategorizedSymbolRenderer) or layer.fields().indexOf(renderer.classAttribute())<0:
                raise ValueError('Choose an existing categorized style with a matching field')
            layer.setRenderer(renderer.clone())
            layer.triggerRepaint()
            project.setDirty(True)
        elif op in ('style','label'):
            apply_style(layer,a)
        else:
            raise ValueError('Unsupported action')
        return {'applied':op,'layer_id':layer.id()}

    def snapshot(self,layer,a,reply):
        p = self.plugin
        client,pid = p.client,p.pid
        def published(project):
            # POST layers returns the project with the new record appended, not a layer.
            layer_record = project['layers'][-1]
            reply({'layer':{k:layer_record[k] for k in ('id','name','resource','project_id')}})
        selected = a.get('selected',True)
        if not isinstance(selected,bool):
            raise ValueError('Use a boolean for selected')
        if isinstance(layer,QgsRasterLayer):
            path = Path(layer.source())
            if selected or layer.providerType()!='gdal' or path.suffix.lower() not in ('.tif','.tiff') or not path.is_file():
                raise ValueError('Only local GeoTIFF with selected=false is supported')
            name = label(layer.name(),'QGIS')+' 快照'
            p.job(lambda:client.import_file(pid,path,name),published,lambda e:reply({'error':e}))
            return
        if not isinstance(layer,QgsVectorLayer) or not layer.crs().isValid():
            raise ValueError('Use a vector layer with a known CRS')
        if selected and not layer.selectedFeatureCount():
            raise ValueError('Empty selection; full layer was not transferred')
        tmp = tempfile.TemporaryDirectory(prefix='geospace-mcp-')
        path = Path(tmp.name)/'snapshot.gpkg'
        opts = QgsVectorFileWriter.SaveVectorOptions()
        opts.driverName,opts.layerName,opts.onlySelectedFeatures = 'GPKG','snapshot',selected
        result = QgsVectorFileWriter.writeAsVectorFormatV3(layer,str(path),QgsProject.instance().transformContext(),opts)
        if result[0] != QgsVectorFileWriter.NoError:
            tmp.cleanup()
            raise ValueError('GPKG export failed')
        name = label(layer.name(),'QGIS')+(' 选择集' if selected else ' 快照')
        def send():
            try:
                return client.import_file(pid,path,name)
            finally:
                tmp.cleanup()
        p.job(send,published,lambda error:reply({'error':error}))
