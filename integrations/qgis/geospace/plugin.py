import html
import tempfile
from pathlib import Path
from qgis.PyQt.QtCore import Qt,QThread,QTimer,pyqtSignal
from qgis.PyQt.QtWidgets import QDockWidget,QWidget,QVBoxLayout,QHBoxLayout,QLineEdit,QComboBox,QPushButton,QTextBrowser,QPlainTextEdit,QInputDialog,QListWidget,QLabel
try:
    from qgis.PyQt.QtGui import QAction
except ImportError:
    from qgis.PyQt.QtWidgets import QAction
from qgis.core import QgsProject,QgsVectorLayer,QgsRasterLayer,QgsVectorFileWriter,QgsCoordinateTransform
from .geospace_desktop import Client,DesktopError

class Job(QThread):
    done=pyqtSignal(object);failed=pyqtSignal(str)
    def __init__(self,fn,parent):super().__init__(parent);self.fn=fn
    def run(self):
        try:self.done.emit(self.fn())
        except Exception as error:self.failed.emit(str(error))

class GeoSpacePlugin:
    def __init__(self,iface):self.iface=iface;self.dock=None;self.jobs=set();self.closing=False
    def initGui(self):
        self.action=QAction('GeoSpace GIS 助手',self.iface.mainWindow());self.action.triggered.connect(self.show)
        self.iface.addPluginToMenu('GeoSpace',self.action);self.iface.addToolBarIcon(self.action)
    def unload(self):
        self.closing=True
        if self.dock:self.timer.stop();self.iface.removeDockWidget(self.dock);self.dock.deleteLater()
        self.iface.removePluginMenu('GeoSpace',self.action);self.iface.removeToolBarIcon(self.action)
        # Let bounded requests finish before unloading their owning QThreads.
        for job in list(self.jobs):job.wait()
    def job(self,fn,done):
        job=Job(fn,self.iface.mainWindow());self.jobs.add(job)
        job.done.connect(lambda value:None if self.closing else done(value));job.failed.connect(lambda error:None if self.closing else self.status.setText(error))
        job.finished.connect(lambda:self.jobs.discard(job));job.finished.connect(job.deleteLater);job.start()
    def show(self):
        if self.dock:self.dock.show();return
        self.dock=QDockWidget('GeoSpace · GIS 助手',self.iface.mainWindow());self.dock.setObjectName('GeoSpaceAssistant')
        widget=QWidget();layout=QVBoxLayout(widget);self.dock.setWidget(widget)
        self.url=QLineEdit('http://127.0.0.1:18780');self.url.setAccessibleName('GeoSpace 服务地址');layout.addWidget(self.url)
        row=QHBoxLayout();self.projects=QComboBox();self.projects.setAccessibleName('GIS工程');row.addWidget(self.projects)
        def button(text,fn,parent=layout):
            item=QPushButton(text);item.clicked.connect(fn);parent.addWidget(item);return item
        button('连接',self.connect,row);button('新建工程',self.create,row);layout.addLayout(row)
        self.projects.currentIndexChanged.connect(self.change)
        row=QHBoxLayout();button('发送活动图层',lambda:self.upload(False),row);button('仅发送选择集',lambda:self.upload(True),row);layout.addLayout(row)
        self.messages=QTextBrowser();self.messages.setOpenExternalLinks(False);layout.addWidget(self.messages,1)
        self.text=QPlainTextEdit();self.text.setAccessibleName('GIS分析请求');self.text.setPlaceholderText('描述分析目标、距离/单位、期望成果…');self.text.setMaximumHeight(110);layout.addWidget(self.text)
        row=QHBoxLayout();button('发送',self.send,row);button('停止',self.stop,row);button('生成模型',self.model,row);layout.addLayout(row)
        self.results=QListWidget();self.results.setAccessibleName('工程成果');self.results.setMaximumHeight(110);layout.addWidget(self.results)
        row=QHBoxLayout();button('刷新图层',lambda:(self.poll(),self.refresh_layers()),row);button('回载选中成果',self.load_result,row);layout.addLayout(row)
        row=QHBoxLayout();button('打开工作台',lambda:self.open_web(None),row);button('审查/运行模型',lambda:self.open_web('model'),row);layout.addLayout(row)
        self.status=QLabel('先启动独立GeoSpace，再连接工程。');self.status.setWordWrap(True);layout.addWidget(self.status)
        self.timer=QTimer(self.dock);self.timer.setInterval(1500);self.timer.timeout.connect(self.poll)
        self.polling=False;self.client=None;self.pid=None
        right=Qt.DockWidgetArea.RightDockWidgetArea if hasattr(Qt,'DockWidgetArea') else Qt.RightDockWidgetArea
        self.iface.addDockWidget(right,self.dock);self.dock.show()
    def connect(self):
        try:self.client=Client(self.url.text().strip())
        except Exception as error:self.status.setText(str(error));return
        self.job(self.client.projects,self.connected)
    def connected(self,projects):
        self.projects.blockSignals(True);self.projects.clear()
        for p in projects:self.projects.addItem(p['name'],p['id'])
        self.projects.blockSignals(False);self.change()
    def create(self):
        if not self.client:self.connect();return
        name,ok=QInputDialog.getText(self.dock,'新建GIS工程','工程名')
        if ok and name.strip():self.job(lambda:self.client.create_project(name.strip()),lambda value:self.connect())
    def change(self,*args):
        self.timer.stop();self.pid=self.projects.currentData()
        if self.pid:self.poll();self.refresh_layers()
    def poll(self):
        if not self.pid or self.polling:return
        self.polling=True;pid=self.pid
        def done(state):
            self.polling=False
            if self.closing or pid!=self.pid:return
            self.messages.setHtml('<br>'.join('<b>'+html.escape('你' if m['role']=='user' else m.get('name','GIS助手'))+'</b><pre style="white-space:pre-wrap">'+html.escape(m.get('text') or (m.get('status','') if m['role']=='tool' else ''))+'</pre>' for m in state['messages'])+'<pre>'+html.escape(state.get('partial',''))+'</pre>')
            self.messages.verticalScrollBar().setValue(self.messages.verticalScrollBar().maximum())
            self.status.setText('分析中…' if state['status']=='running' else state.get('error') or '已连接 · '+str(state.get('model','')))
            if state['status']=='running':self.timer.start()
            else:self.timer.stop();self.refresh_layers()
        job=Job(lambda:self.client.snapshot(pid),self.iface.mainWindow());self.jobs.add(job)
        job.done.connect(done);job.failed.connect(lambda e:(setattr(self,'polling',False),self.status.setText(e),self.timer.stop()))
        job.finished.connect(lambda:self.jobs.discard(job));job.finished.connect(job.deleteLater);job.start()
    def send(self):
        text=self.text.toPlainText().strip();pid=self.pid
        if not pid or not text:return
        self.job(lambda:self.client.send(pid,text),lambda value:(self.text.clear(),self.poll(),self.timer.start()))
    def stop(self):
        if self.pid:self.job(lambda:self.client.stop(self.pid),lambda value:self.poll())
    def model(self):self.text.setPlainText('为当前工程生成分析模型：核对相关输入、CRS、分辨率与单位，校验后保存草稿，不运行。目标：')
    def open_web(self,view):
        if self.pid:
            from qgis.PyQt.QtGui import QDesktopServices
            from qgis.PyQt.QtCore import QUrl
            QDesktopServices.openUrl(QUrl(self.client.link(self.pid,view)))
    def upload(self,selected):
        if not self.pid or not self.client:self.status.setText('请先连接工程');return
        layer=self.iface.activeLayer()
        try:
            temporary=tempfile.TemporaryDirectory(prefix='geospace-qgis-');root=Path(temporary.name)
            if isinstance(layer,QgsVectorLayer):
                if selected and not layer.selectedFeatureCount():raise DesktopError('选择集为空；没有发送整层')
                if not layer.crs().isValid():raise DesktopError('图层没有有效CRS，请先核实')
                file=root/'snapshot.gpkg';options=QgsVectorFileWriter.SaveVectorOptions();options.driverName='GPKG';options.layerName='snapshot';options.onlySelectedFeatures=selected
                result=QgsVectorFileWriter.writeAsVectorFormatV3(layer,str(file),QgsProject.instance().transformContext(),options)
                if result[0]!=QgsVectorFileWriter.NoError:raise DesktopError('GeoPackage快照导出失败：'+str(result[1]))
            elif isinstance(layer,QgsRasterLayer):
                if selected:raise DesktopError('栅格没有矢量选择集，请发送原始TIFF')
                file=Path(layer.source())
                if layer.providerType()!='gdal' or file.suffix.lower() not in ('.tif','.tiff') or not file.is_file():raise DesktopError('先将真实栅格导出为GeoTIFF；不发送WMS预览或虚拟样式')
            else:raise DesktopError('请选择矢量图层或本地GeoTIFF')
            pid=self.pid;name=layer.name()+('（选择集快照）' if selected else '（QGIS快照）')
            self.status.setText('正在传输快照…')
            def transfer():
                try:return self.client.import_file(pid,file,name)
                finally:temporary.cleanup()
            self.job(transfer,lambda value:(self.status.setText('已发送；后续桌面编辑不会自动覆盖该快照'),self.refresh_layers()))
        except Exception as error:
            if 'temporary' in locals():temporary.cleanup()
            self.status.setText(str(error))
    def refresh_layers(self):
        if not self.pid:return
        pid=self.pid
        def done(project):
            if pid!=self.pid:return
            self.layers=project['layers'];self.results.clear()
            for layer in self.layers:self.results.addItem(layer['name'])
        self.job(lambda:self.client.project(pid),done)
    def load_result(self):
        index=self.results.currentRow()
        if index<0:return
        layer=self.layers[index];pid=self.pid;key=pid+':'+layer['id']+':'+str(layer['resource'].get('version',''))
        if any(v.customProperty('geospace/source')==key for v in QgsProject.instance().mapLayers().values()):self.status.setText('此版本已回载');return
        root=Path.home()/'.geospace'/'desktop-results'/pid
        def done(path):
            result=QgsRasterLayer(str(path),layer['name']) if path.suffix=='.tif' else QgsVectorLayer(str(path),layer['name'],'ogr')
            if not result.isValid():self.status.setText('宿主无法读取下载成果');return
            result.setCustomProperty('geospace/source',key);QgsProject.instance().addMapLayer(result);canvas=self.iface.mapCanvas();extent=QgsCoordinateTransform(result.crs(),canvas.mapSettings().destinationCrs(),QgsProject.instance()).transformBoundingBox(result.extent());canvas.setExtent(extent);canvas.refresh();self.status.setText('成果已回载；与Web成果ID绑定')
        self.job(lambda:self.client.download_layer(pid,layer,root),done)
