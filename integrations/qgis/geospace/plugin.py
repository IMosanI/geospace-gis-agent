"""GeoSpace dock, local metadata sessions and native Processing provider."""
import hashlib
import html
import json
from pathlib import Path
import re
import tempfile
import time
import uuid

from qgis.PyQt.QtCore import Qt, QThread, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QDockWidget, QInputDialog
try:
    from qgis.PyQt.QtGui import QAction
except ImportError:
    from qgis.PyQt.QtWidgets import QAction
from qgis.core import (QgsApplication, QgsCoordinateTransform, QgsProject, QgsRasterLayer,
                       QgsVectorFileWriter, QgsVectorLayer)

from .desktop_context import read_context
from .geospace_desktop import Client, DesktopError
from .assistant_ui import build
from .processing_provider import GeoSpaceProvider


class Job(QThread):
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, fn, parent):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn())
        except Exception as exc:
            self.failed.emit(str(exc))


def output_key(layer):
    resource = layer['resource']
    return layer['id'], resource['id'], resource['version']


def present_style(qgis_layer, style):
    # Optional display metadata. Never mutates features or the uploaded GeoSpace layer.
    opacity = style.get('opacity')
    if isinstance(opacity, (int, float)) and 0 <= opacity <= 1:
        qgis_layer.setOpacity(opacity)
    if not isinstance(qgis_layer, QgsVectorLayer) or style.get('classification'):
        return
    renderer = qgis_layer.renderer()
    symbol = renderer.symbol() if renderer and hasattr(renderer, 'symbol') else None
    color = style.get('color')
    if symbol and isinstance(color, str) and re.fullmatch(r'#[a-fA-F0-9]{6}', color):
        symbol.setColor(QColor(color))


class GeoSpacePlugin:
    def __init__(self, iface):
        self.iface = iface
        self.dock = self.client = self.pid = self.sid = self.provider = None
        self.bridge = None
        self.jobs = set()
        self.closing = False
        self.epoch = self.auto_epoch = self.sequence = 0
        self.polling = self.monitoring = self.uploading = False
        self.last_meta = self.inflight_context = None
        self.loaded_keys = set()
        self.baseline = None
        self.bindings = []
        self.layers = []
        self.last_sent = 0.0
        self.connecting = self.sending = self.running = self.awaiting = False
        self.configured = None
        self.layer_read = self.turn_serial = 0

    def initGui(self):
        self.action = QAction('GeoSpace GIS 助手', self.iface.mainWindow())
        self.action.triggered.connect(self.show)
        self.iface.addPluginToMenu('GeoSpace', self.action)
        self.iface.addToolBarIcon(self.action)
        self.remote = QAction('允许本机 MCP 读取快照、控制地图与新建布局', self.iface.mainWindow())
        self.remote.setCheckable(True)
        self.remote.setEnabled(False)
        self.remote.toggled.connect(self.toggle_remote)
        self.iface.addPluginToMenu('GeoSpace', self.remote)
        provider = GeoSpaceProvider()
        if QgsApplication.processingRegistry().addProvider(provider):
            self.provider = provider

    def toggle_remote(self, enabled):
        if self.bridge:
            self.bridge.close()
            self.bridge = None
        if enabled and self.pid and self.client:
            try:
                from .bridge import Bridge
                self.bridge = Bridge(self)
                self.status.setText('MCP 桌面联动已开启 · 切换工程或关闭面板即停止')
            except Exception as exc:
                self.remote.setChecked(False)
                self.status.setText(str(exc))

    def wire(self, signal, slot):
        signal.connect(slot)
        self.bindings.append((signal, slot))

    def unload(self):
        self.closing = True
        if self.dock:
            self.drop_consent()
            self.timer.stop()
            for signal, slot in self.bindings:
                try:
                    signal.disconnect(slot)
                except (TypeError, RuntimeError): pass
            self.bindings.clear()
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
        if self.provider:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None
        self.iface.removePluginMenu('GeoSpace', self.remote)
        self.iface.removePluginMenu('GeoSpace', self.action)
        self.iface.removeToolBarIcon(self.action)
        # Never destroy a running QThread. Calls only use finite-time loopback requests.
        for job in list(self.jobs):
            job.wait()

    def job(self, fn, done=None, failed=None, scoped=True):
        epoch = self.epoch
        work = Job(fn, self.iface.mainWindow())
        self.jobs.add(work)

        def current():
            return not self.closing and (not scoped or self.epoch == epoch)

        work.done.connect(lambda value: done(value) if current() and done else None)
        work.failed.connect(lambda msg: (failed or self.status.setText)(msg) if current() else None)
        work.finished.connect(lambda: self.jobs.discard(work))
        work.finished.connect(work.deleteLater)
        work.start()

    def show(self):
        if self.dock:
            self.dock.show()
            return
        self.dock = QDockWidget('GeoSpace · GIS 助手', self.iface.mainWindow())
        self.dock.setObjectName('GeoSpaceAssistant')
        build(self)
        self.gallery.reset()

        self.timer = QTimer(self.dock)
        self.timer.setInterval(1500)
        self.timer.timeout.connect(self.poll)
        self.heartbeat = QTimer(self.dock)
        self.heartbeat.setInterval(20000)
        self.heartbeat.timeout.connect(self.publish_context)
        self.debounce = QTimer(self.dock)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(350)
        self.debounce.timeout.connect(self.publish_context)
        self.result_timer = QTimer(self.dock)
        self.result_timer.setInterval(3500)
        self.result_timer.timeout.connect(self.check_outputs)
        self.wire(self.iface.currentLayerChanged, self.context_changed)
        self.wire(self.iface.mapCanvas().extentsChanged, self.context_changed)
        self.wire(self.iface.mapCanvas().selectionChanged, self.context_changed)
        self.wire(QgsProject.instance().cleared, self.native_project_changed)
        self.wire(self.dock.visibilityChanged, self.visibility)
        self.update_controls()
        right = Qt.DockWidgetArea.RightDockWidgetArea if hasattr(Qt, 'DockWidgetArea') else Qt.RightDockWidgetArea
        self.iface.addDockWidget(right, self.dock)
        self.dock.show()

    def update_controls(self):
        if not hasattr(self,'map_link') or not hasattr(self,'status'): return
        active=bool(self.client and self.pid and not self.closing)
        self.remote.setEnabled(active)
        self.mcp_toggle.setEnabled(active)
        self.map_link.controls()
        for w in (self.share,self.auto,self.selection_button,self.upload_button,self.layers_button,self.web_button,
                  self.review_button,self.text,self.show_gallery):
            w.setEnabled(active)
        self.load_button.setEnabled(active and self.results.currentRow() >= 0)
        self.send_button.setEnabled(active and self.configured is not False and not self.running and not self.sending
                                    and not self.awaiting and bool(self.text.toPlainText().strip()))
        self.model_button.setEnabled(active and not self.running and not self.sending and not self.text.toPlainText().strip())
        self.stop_button.setEnabled(active and self.running)
        self.disconnect_button.setEnabled(bool(self.client));self.create_button.setEnabled(bool(self.client) and not self.connecting)
        self.connect_button.setEnabled(not self.connecting);self.connect_button.setText('重连' if self.client and not self.connecting else '连接')
        self.projects.setEnabled(bool(self.client) and self.projects.count()>0 and not self.connecting)
        self.connection.setText('连接中' if self.connecting else '已连接' if self.client else '未连接')
        self.question.setVisible(active and self.awaiting)

    def visibility(self, visible):
        if not visible and self.dock:
            self.drop_consent()

    def native_project_changed(self, *unused):
        # Native project changes invalidate grants even if both use the same remote GIS project.
        if self.dock and not self.closing:
            self.epoch += 1
            self.drop_consent()
            self.polling = self.uploading = self.sending = False
            self.gallery.reset()
            self.loaded_keys.clear()
            self.status.setText('QGIS 工程已切换；地图联动、桌面共享与自动回载已关闭')

    def drop_consent(self):
        self.remote.setChecked(False)
        self.map_link.stop()
        self.share.setChecked(False)
        self.auto.setChecked(False)
        self.debounce.stop()
        self.heartbeat.stop()
        self.result_timer.stop()

    def select_project(self, client, pid):
        self.drop_consent()
        self.epoch += 1
        self.client, self.pid = client, pid
        self.polling = self.uploading = self.running = self.sending = self.awaiting = False
        self.configured = None
        self.timer.stop()
        self.layers = []
        self.loaded_keys.clear()
        self.results.clear()
        self.messages.clear()
        self.text.clear()  # never submit a draft written for another project
        self.gallery.reset()
        self.chat_hint.setText('描述一个分析目标；工具运行产生的成果可在「成果」查看。' if pid else
                               '先连接本机 GeoSpace，选择工程后描述分析目标。')
        self.update_controls()

    def disconnect(self):
        self.connecting=False
        self.select_project(None, None)
        self.projects.blockSignals(True)
        self.projects.clear()
        self.projects.blockSignals(False)
        self.update_controls()
        self.status.setText('已断开')

    def connect(self):
        self.disconnect()
        try:
            client = Client(self.url.text().strip())
        except (ValueError, DesktopError) as exc:
            self.status.setText(str(exc))
            return
        self.connecting=True
        self.client = client;self.update_controls()
        self.status.setText('正在连接本机 GeoSpace…')
        def failed(msg):
            self.disconnect()
            self.status.setText('连接失败：'+str(msg))
            self.chat_hint.setText('请启动独立 GeoSpace，在「联动」核对本机地址后重试。')
        self.job(client.projects, self.connected, failed)

    def connected(self, projects):
        self.connecting=False
        self.projects.blockSignals(True)
        self.projects.clear()
        for p in projects:
            self.projects.addItem(p['name'], p['id'])
        self.projects.blockSignals(False)
        self.change()
        if not self.pid:
            self.chat_hint.setText('已连接，但尚无工程。到「联动」点击「新建工程」开始。')
            self.status.setText('服务已连接 · 暂无工程')

    def create(self):
        if not self.client:
            self.connect()
            return
        name, ok = QInputDialog.getText(self.dock, '新建GIS工程', '工程名')
        client = self.client
        if ok and name.strip():
            self.job(lambda: client.create_project(name.strip()), lambda _: self.connect())

    def change(self, *unused):
        self.select_project(self.client, self.projects.currentData())
        if self.pid:
            self.status.setText('本机已连接 · '+(self.projects.currentText() or '工程就绪'))
            self.poll()
            self.refresh_layers()
            self.gallery.refresh()

    def toggle_share(self, enabled):
        if not enabled:
            sid, client, pid = self.sid, self.client, self.pid
            self.sid = self.inflight_context = self.last_meta = None
            self.heartbeat.stop()
            self.debounce.stop()
            if sid and client and pid:
                self.job(lambda: client.close_desktop_session(pid, sid), failed=lambda _: None)
            return
        if not self.client or not self.pid:
            self.share.setChecked(False)
            return
        self.sid = str(uuid.uuid4())
        self.sequence = 0
        self.last_sent = 0.0
        self.heartbeat.start()
        self.publish_context()

    def context_changed(self, *unused):
        if self.sid and not self.closing:
            self.debounce.start()

    def publish_context(self):
        sid, client, pid = self.sid, self.client, self.pid
        if not sid or not client or not pid or self.inflight_context == sid or self.closing:
            return
        try:
            metadata = read_context(self.iface, pid, sid, client.origin)
        except (ValueError, RuntimeError, AttributeError) as exc:
            self.status.setText('未发送桌面元数据：' + str(exc))
            return
        if metadata == self.last_meta and time.monotonic() - self.last_sent < 15:
            return
        self.sequence += 1
        self.inflight_context = sid
        payload = dict(metadata, sequence=self.sequence)

        def success(_):
            if sid != self.sid: return
            self.last_sent = time.monotonic()
            self.last_meta = metadata
            self.inflight_context = None
            # Catch a change during an outstanding publish without queuing stale payloads.
            self.debounce.start()

        def failure(error):
            if sid != self.sid: return
            self.inflight_context = None
            if 'expired or closed' in error.lower():
                self.share.setChecked(False)
                self.status.setText('会话已过期。请确认当前工程后重新开启上下文共享。')
            else:
                self.status.setText('上下文未共享：' + error + '；将于下次心跳重试')
        self.job(lambda: client.publish_desktop_context(pid, sid, payload), success, failure)

    def poll(self):
        if not self.pid or self.polling: return
        self.polling = True
        client, pid = self.client, self.pid

        revision=self.turn_serial
        def done(state):
            self.polling = False
            if revision!=self.turn_serial:
                self.poll();return
            if state.get('project_id',pid) != pid:
                self.status.setText('响应与当前工程不符，未显示会话。');return
            was_running=self.running
            self.configured=state.get('configured')
            self.running=state.get('status') == 'running'
            question=state.get('pending_question') or {}
            self.awaiting=bool(question and question.get('project_id',pid)==pid)
            def escaped(value):return html.escape(str(value or ''))[:32000]
            messages=[]
            for m in state.get('messages',[])[-128:]:
                if not isinstance(m,dict):continue
                role=m.get('role')
                if role=='tool':
                    name='工具 · '+str(m.get('name') or 'GIS')
                    body={'running':'正在执行','done':'已完成','failed':'执行失败'}.get(m.get('status'),'状态未知')
                else:
                    name={'user':'你','assistant':'GIS 助手','notice':'运行提示'}.get(role,'消息')
                    body=m.get('text')
                messages.append('<p><b>'+escaped(name)+'</b><br>'+escaped(body).replace('\n','<br>')+'</p>')
            if state.get('partial'):messages.append('<p><b>GIS 助手</b><br>'+escaped(state['partial']).replace('\n','<br>')+'</p>')
            bar=self.messages.verticalScrollBar()
            old_y=bar.value();follow=old_y>=bar.maximum()-6
            self.messages.setHtml(''.join(messages))
            bar.setValue(bar.maximum() if follow else old_y)
            self.chat_hint.setText('等待确认：'+str(question.get('title') or '分析参数')[:160] if self.awaiting else
                                   '尚未配置助手模型。工程成果仍可查看；请在工作台配置模型。' if self.configured is False else
                                   '助手正在处理，请留意待确认的参数。' if self.running else
                                   '描述一个分析目标，或先用模型草稿梳理步骤。' if not messages else
                                   '以下是此工程的会话记录。')
            self.update_controls()
            self.status.setText('正在分析…' if self.running else state.get('error') or ('本机已连接 · '+str(state.get('model') or '工程就绪')))
            if state['status'] == 'running':
                self.timer.start()
            else:
                self.timer.stop()
                # change() already populated both catalogs. Do not flash the
                # loading state or clear an inspected preview on idle connect.
                if was_running:
                    self.refresh_layers()
                    self.gallery.refresh()

        def failed(msg):
            self.polling = False
            if revision!=self.turn_serial:
                self.poll();return
            self.timer.stop()
            self.status.setText('无法读取助手对话：'+msg)
            self.chat_hint.setText('对话暂不可用；仍可查看已提交的工程成果。')
        self.job(lambda: client.snapshot(pid), done, failed)

    def send(self):
        text, pid, client = self.text.toPlainText().strip(), self.pid, self.client
        if pid and text and not self.sending and not self.running and not self.awaiting and self.configured is not False:
            self.sending=True;self.update_controls()
            def accepted(_):
                self.turn_serial+=1;self.sending=False;self.running=True
                if self.text.toPlainText().strip()==text:self.text.clear()
                self.update_controls();self.poll();self.timer.start()
            def failed(msg):
                self.sending=False;self.update_controls();self.status.setText('未发送，已保留草稿：'+msg)
            self.job(lambda:client.send(pid,text),accepted,failed)

    def stop(self):
        pid, client = self.pid, self.client
        if pid: self.job(lambda: client.stop(pid), lambda _: self.poll())

    def model(self):
        if self.text.toPlainText().strip():return
        self.text.setPlainText('为当前工程生成分析模型：核对相关输入、CRS、分辨率与单位，校验后保存草稿，不运行。目标：')

    def open_web(self, view):
        if self.pid:
            from qgis.PyQt.QtGui import QDesktopServices
            from qgis.PyQt.QtCore import QUrl
            QDesktopServices.openUrl(QUrl(self.client.link(self.pid, view)))

    def upload(self, selected):
        if not self.pid or not self.client or self.uploading:
            self.status.setText('请先连接工程；等待进行中的快照传输')
            return
        client, pid = self.client, self.pid
        layer = self.iface.activeLayer()
        try:
            temporary = tempfile.TemporaryDirectory(prefix='geospace-qgis-')
            root = Path(temporary.name)
            if isinstance(layer, QgsVectorLayer):
                if selected and not layer.selectedFeatureCount():
                    raise DesktopError('选择集为空；没有发送整层')
                if not layer.crs().isValid(): raise DesktopError('图层没有有效CRS，请先核实')
                file = root / 'snapshot.gpkg'
                options = QgsVectorFileWriter.SaveVectorOptions()
                options.driverName, options.layerName, options.onlySelectedFeatures = 'GPKG', 'snapshot', selected
                result = QgsVectorFileWriter.writeAsVectorFormatV3(layer, str(file), QgsProject.instance().transformContext(), options)
                if result[0] != QgsVectorFileWriter.NoError: raise DesktopError('GeoPackage快照导出失败：' + str(result[1]))
            elif isinstance(layer, QgsRasterLayer):
                if selected: raise DesktopError('栅格没有矢量选择集，请发送原始TIFF')
                file = Path(layer.source())
                if layer.providerType() != 'gdal' or file.suffix.lower() not in ('.tif', '.tiff') or not file.is_file():
                    raise DesktopError('先将真实栅格导出为GeoTIFF；不发送WMS预览或虚拟样式')
            else: raise DesktopError('请选择矢量图层或本地GeoTIFF')
            name = layer.name() + ('（选择集快照）' if selected else '（QGIS快照）')
            self.uploading = True
            self.status.setText('正在传输快照…')

            def transfer():
                try: return client.import_file(pid, file, name)
                finally: temporary.cleanup()

            def done(_):
                self.uploading = False
                self.status.setText('已发送；后续桌面编辑不会自动覆盖该快照')
                self.refresh_layers()

            def failed(msg):
                self.uploading = False
                self.status.setText(msg)
            self.job(transfer, done, failed)
        except Exception as exc:
            if 'temporary' in locals(): temporary.cleanup()
            self.status.setText(str(exc))

    def refresh_layers(self):
        client, pid = self.client, self.pid
        if not pid: return

        self.layer_read+=1;serial=self.layer_read
        def done(project):
            if serial!=self.layer_read or project.get('id',pid)!=pid:return
            previous=self.results.currentRow()
            lid=self.layers[previous]['id'] if 0<=previous<len(self.layers) else None
            self.layers=project['layers'];self.results.blockSignals(True);self.results.clear()
            for layer in self.layers:self.results.addItem(layer['name'])
            if lid:self.results.setCurrentRow(next((i for i,row in enumerate(self.layers) if row['id']==lid),-1))
            self.results.blockSignals(False);self.update_controls()
        self.job(lambda:client.project(pid),done)

    def toggle_auto(self, enabled):
        self.auto_epoch += 1
        self.baseline = None
        self.monitoring = False
        self.result_timer.stop()
        if enabled and self.client and self.pid:
            self.result_timer.start()
            self.check_outputs()

    def check_outputs(self):
        if not self.auto.isChecked() or self.monitoring or not self.pid: return
        self.monitoring = True
        client, pid, gen = self.client, self.pid, self.auto_epoch

        def done(rows):
            if self.auto_epoch != gen: return
            self.monitoring = False
            lookup = {output_key(row): row for row in rows}
            if self.baseline is None:
                self.baseline = set(lookup)
                self.status.setText('已记录既有成果；仅回载此后新完成的空间成果')
                return
            # Bound outstanding native additions; catch up on subsequent polls.
            fresh = [k for k in lookup if k not in self.baseline][:max(0, 4 - len(self.loaded_keys))]
            if len(self.baseline) + len(fresh) > 2048:
                self.auto.setChecked(False)
                self.status.setText('本次跟踪已达上限。重新开启可从当前成果列表建立新基线。')
                return
            for key in fresh:
                self.baseline.add(key)
                self.fetch_layer(lookup[key], gen)
            if fresh: self.refresh_layers()

        def failed(msg):
            if self.auto_epoch == gen:
                self.monitoring = False
                self.status.setText('检查新成果失败：' + msg)
        self.job(lambda: client.completed_outputs(pid), done, failed)

    def load_result(self):
        index = self.results.currentRow()
        if 0 <= index < len(self.layers): self.fetch_layer(self.layers[index])

    def fetch_layer(self, layer, auto_gen=None):
        pid, client = self.pid, self.client
        layer_id, resource_id, version = output_key(layer)
        # Key includes resource ID as well as its version; names are not stable identifiers.
        key = json.dumps([client.origin, pid, layer_id, resource_id, version], separators=(',', ':'))

        def present():
            return any(v.customProperty('geospace/identity') == key for v in QgsProject.instance().mapLayers().values())

        if key in self.loaded_keys or present():
            if auto_gen is None: self.status.setText('此版本已回载')
            return
        self.loaded_keys.add(key)
        root = Path.home() / '.geospace' / 'desktop-results' / hashlib.sha256((client.origin + ':' + pid).encode()).hexdigest()[:24]

        def transfer():
            root.mkdir(parents=True, exist_ok=True)
            # Isolated staging area; on stale response, the temporary directory is released without loading a layer.
            stage = tempfile.TemporaryDirectory(prefix='.download-', dir=root)
            try:
                return stage, Path(client.download_layer(pid, layer, stage.name))
            except BaseException:
                stage.cleanup()
                raise

        def done(result):
            self.loaded_keys.discard(key)
            stage, src = result
            persistent = None
            try:
                if auto_gen is not None and (self.auto_epoch != auto_gen or not self.auto.isChecked()): return
                if present(): return
                if src.suffix.lower() not in ('.geojson', '.tif'): raise DesktopError('仅支持已核验矢量/栅格成果')
                # Use a fresh path for every permanent local copy; never overwrite an open dataset.
                persistent = root / (uuid.uuid4().hex + src.suffix.lower())
                src.rename(persistent)
                native = (QgsRasterLayer(str(persistent), layer['name']) if persistent.suffix == '.tif' else
                          QgsVectorLayer(str(persistent), layer['name'], 'ogr'))
                if not native.isValid(): raise DesktopError('宿主无法读取下载成果')
                if isinstance(native, QgsVectorLayer): native.setReadOnly(True)
                native.setCustomProperty('geospace/identity', key)
                native.setCustomProperty('geospace/project', pid)
                native.setCustomProperty('geospace/origin', client.origin)
                native.setCustomProperty('geospace/layer', layer_id)
                native.setCustomProperty('geospace/version', version)
                native.setCustomProperty('geospace/resource', resource_id)
                present_style(native, layer.get('style', {}))
                canvas = self.iface.mapCanvas()
                prev_extent = canvas.extent()
                prev_layer = self.iface.activeLayer()
                QgsProject.instance().addMapLayer(native)
                if auto_gen is not None:
                    if prev_layer is not None and hasattr(self.iface, 'setActiveLayer'):
                        self.iface.setActiveLayer(prev_layer)
                    if not prev_extent.isEmpty() and canvas.extent() != prev_extent:
                        canvas.setExtent(prev_extent)
                        canvas.refresh()
                persistent = None  # QGIS now owns a reference to this file.
                if auto_gen is None and not native.extent().isEmpty():
                    canvas = self.iface.mapCanvas()
                    extent = QgsCoordinateTransform(native.crs(), canvas.mapSettings().destinationCrs(), QgsProject.instance()).transformBoundingBox(native.extent())
                    canvas.setExtent(extent)
                    canvas.refresh()
                self.status.setText('成果副本已回载；保留服务图层与版本，不覆盖原数据')
            except Exception as exc:
                self.status.setText('回载失败：' + str(exc))
                if persistent is not None:
                    try: persistent.unlink(missing_ok=True)
                    except OSError: pass
            finally:
                stage.cleanup()

        def failed(msg):
            self.loaded_keys.discard(key)
            self.status.setText('回载失败，可手动重试：' + msg)
        self.job(transfer, done, failed)
