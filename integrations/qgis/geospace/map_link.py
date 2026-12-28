"""Opt-in, project-scoped viewport beacons. Only plain dicts cross the GUI thread.

The map link is independent of desktop metadata and project/layer/view-state writes.
A follower moves only its own canvas. In particular, a selection beacon is a
geographic focus area, never an invitation to select, edit or fetch features.
"""
from collections import deque
import math
import re
from threading import Event, Lock
import time
import uuid

from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QStackedWidget, QWidget
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException,
                       QgsFeatureRequest, QgsPointXY, QgsProject, QgsRectangle, QgsVectorLayer)


HOSTS = {'geospace-web': 'GeoSpace Web', 'qgis': 'QGIS', 'arcgis-pro': 'ArcGIS Pro'}


def numbers(rect):
    return [rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum()]


def valid_bounds(bounds, *, area=False):
    return (isinstance(bounds, (list, tuple)) and len(bounds) == 4 and
            all(type(n) in (float, int) and math.isfinite(n) for n in bounds) and
            ((bounds[0] < bounds[2] and bounds[1] < bounds[3]) if area else
             (bounds[0] <= bounds[2] and bounds[1] <= bounds[3])))


def in_crs(bounds, source, dest, context=None):
    if not source.isValid() or not dest.isValid():
        raise ValueError('坐标系无效；请先为图层和地图设置正确的坐标系。')
    if source == dest:
        return list(bounds)
    transform = QgsCoordinateTransform(source, dest, context if context is not None else QgsProject.instance().transformContext())
    transform.setAllowFallbackTransforms(False)
    if not transform.isValid():
        raise ValueError('本机不能转换此坐标系，未移动或发布地图。')
    if bounds[0] < bounds[2] and bounds[1] < bounds[3]:
        result = numbers(transform.transformBoundingBox(QgsRectangle(*bounds)))
    else:
        # transformBoundingBox treats zero-height/width as empty on some hosts.
        x, y, x2, y2 = bounds
        count = 1 if x == x2 and y == y2 else 33
        points = [transform.transform(QgsPointXY(x + (x2-x)*i/max(1,count-1),
                                               y + (y2-y)*i/max(1,count-1))) for i in range(count)]
        result = [min(p.x() for p in points), min(p.y() for p in points),
                  max(p.x() for p in points), max(p.y() for p in points)]
    if not valid_bounds(result):
        raise ValueError('范围无法转换到目标坐标系。')
    return result


def require_usable_area(crs, bounds):
    # QgsCRS.bounds is its known WGS84 area of use, not a rectangle in native map units.
    area = crs.bounds()
    if area.isNull() or not area.isFinite():
        return  # Custom CRS: do not invent an area; require the actual native transform.
    w, s, e, n = bounds
    aw, ab, ae, at = numbers(area)
    tol = 1e-7
    inside_x = (w >= aw-tol and e <= ae+tol if aw <= ae else w >= aw-tol or e <= ae+tol)
    if not inside_x or s < ab-tol or n > at+tol:
        raise ValueError('范围超出地图坐标系的适用区域，请选择合适的本地坐标系。')


def source_view(bounds, source, *, area=False, context=None):
    if not valid_bounds(bounds, area=area) or not source.isValid():
        raise ValueError('请先设置有效的地图范围与坐标系。')
    auth = source.authid().upper()
    if auth != 'OGC:CRS84' and not re.fullmatch(r'EPSG:[0-9]{1,8}', auth):
        bounds = in_crs(bounds, source, QgsCoordinateReferenceSystem('EPSG:4326'), context)
        require_usable_area(source, bounds)
        auth = 'EPSG:4326'
    return {'crs': auth, 'extent': bounds}


def selection_focus(layer, context=None):
    if not isinstance(layer, QgsVectorLayer) or not layer.isValid():
        raise ValueError('请先激活一个已选择要素的矢量图层。')
    count = layer.selectedFeatureCount()
    if count < 1:
        raise ValueError('当前图层未选中任何要素。')
    rect = layer.boundingBoxOfSelected()
    if rect.isNull():
        raise ValueError('选择集没有可用的空间范围。')
    bounds = numbers(rect)
    # QGIS 3.x pads *only* the all-zero bbox to [-1,-1,1,1] (even for a
    # single point at 0,0). Disambiguate that sentinel without reading fields.
    if bounds == [-1, -1, 1, 1]:
        exact = None
        for feat in layer.getSelectedFeatures(QgsFeatureRequest().setNoAttributes()):
            geometry = feat.geometry()
            if geometry.isNull() or geometry.isEmpty():
                continue
            b = numbers(geometry.boundingBox())
            if valid_bounds(b):
                exact = b if exact is None else [min(exact[0], b[0]), min(exact[1], b[1]),
                                                 max(exact[2], b[2]), max(exact[3], b[3])]
        if exact is None:
            raise ValueError('选择集没有可用的空间范围。')
        bounds = exact
    return {'kind': 'selection', 'view': source_view(bounds, layer.crs(), context=context), 'selection_count': count}


class Driver:
    """Serialize close after any accepted HTTP publish, including a slow first POST."""
    def __init__(self, client, pid):
        self.client, self.pid, self.sid = client, pid, str(uuid.uuid4())
        self.retired, self.gate = Event(), Lock()

    def post(self, body):
        with self.gate:
            if not self.retired.is_set():
                return self.client.publish_map_link(self.pid, self.sid, body)

    def close(self):
        with self.gate:
            self.client.close_map_link(self.pid, self.sid)


class MapLink:
    def __init__(self, plugin, layout):
        self.plugin, self.canvas = plugin, plugin.iface.mapCanvas()
        self.mode, self.driver, self.target, self.held = 'off', None, None, None
        self.project = None
        self.generation = 0
        self.local_sids = deque(maxlen=64)
        self.hosts = {}
        self.last_seq = self.seq = 0
        self.last_area = self.last_body = None
        self.last_sent = 0.0
        self.reading = self.writing = False
        row = QHBoxLayout()
        row.addWidget(QLabel('地图联动'))
        self.mode_box = QComboBox()
        self.mode_box.setAccessibleName('地图联动模式')
        for code, name in [('off', '关闭'), ('drive', '共享我的视图'), ('follow', '跟随指定来源')]:
            self.mode_box.addItem(name, code)
        row.addWidget(self.mode_box, 1)
        layout.addLayout(row)
        # A single stable-height controls row avoids resizing the canvas every
        # time a source disappears or the operator switches between modes.
        self.pages = QStackedWidget()
        note = QLabel('仅联动二维地图范围。')
        note.setWordWrap(True)
        self.pages.addWidget(note)
        drive_page = QWidget()
        row = QHBoxLayout(drive_page)
        row.setContentsMargins(0, 0, 0, 0)
        self.sources = QComboBox()
        self.sources.setAccessibleName('选择要跟随的地图会话')
        self.sources.addItem('选择来源（不会自动跟随）', None)
        self.focus = QPushButton('共享选择范围')
        self.focus.setToolTip('只共享本次选择的外包矩形和数量，不发送要素。范围保持，直到手动恢复视口。')
        self.resume = QPushButton('恢复共享视口')
        row.addWidget(self.focus)
        row.addWidget(self.resume)
        self.pages.addWidget(drive_page)
        self.pages.addWidget(self.sources)
        layout.addWidget(self.pages)
        self.note = QLabel()
        policy = QSizePolicy.Policy if hasattr(QSizePolicy, 'Policy') else QSizePolicy
        self.note.setSizePolicy(policy.Ignored, policy.Fixed)
        self.note.setFixedHeight(2*self.note.fontMetrics().lineSpacing()+4)
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText if hasattr(Qt, 'TextFormat') else Qt.PlainText)
        layout.addWidget(self.note)
        self.mode_box.currentIndexChanged.connect(self.mode_changed)
        self.sources.activated.connect(self.choose_source)
        self.focus.clicked.connect(self.share_selection)
        self.resume.clicked.connect(self.resume_view)
        self.beat = QTimer(plugin.dock)
        self.beat.setInterval(20000)
        self.beat.timeout.connect(self.publish)
        self.debounce = QTimer(plugin.dock)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(350)
        self.debounce.timeout.connect(self.publish)
        self.poll = QTimer(plugin.dock)
        self.poll.setInterval(2200)
        self.poll.timeout.connect(self.discover)
        plugin.wire(self.canvas.extentsChanged, self.viewport_changed)
        plugin.wire(self.canvas.destinationCrsChanged, self.scope_changed)
        self.controls()

    def controls(self):
        self.mode_box.setEnabled(bool(self.plugin.client and self.plugin.pid and not self.plugin.closing))
        self.pages.setCurrentIndex({'off':0, 'drive':1, 'follow':2}[self.mode])
        self.resume.setEnabled(self.held is not None)


    def say(self, text):
        self.note.setText(text)
        self.note.setToolTip(text)  # preserves longer diagnostics in narrow docks
        self.note.setAccessibleDescription(text)

    def stop(self, message=''):
        self.generation += 1
        old = self.driver
        self.mode, self.driver, self.target, self.held = 'off', None, None, None
        self.project = None
        self.reading = self.writing = False
        self.last_seq = self.seq = 0
        self.last_area = self.last_body = None
        self.last_sent = 0.0
        for timer in (self.debounce, self.beat, self.poll):
            timer.stop()
        self.hosts.clear()
        self.sources.clear()
        self.sources.addItem('选择来源（不会自动跟随）', None)
        self.mode_box.blockSignals(True)
        self.mode_box.setCurrentIndex(self.mode_box.findData('off'))
        self.mode_box.blockSignals(False)
        self.say(message)
        self.controls()
        if old:
            old.retired.set()
            self.plugin.job(old.close, failed=lambda _: None, scoped=False)

    def scope_changed(self, *unused):
        if self.mode != 'off':
            self.stop('地图或坐标系已切换；请重新选择联动模式。')

    def active(self):
        if self.mode == 'off' or self.plugin.closing:
            return False
        if self.plugin.iface.mapCanvas() is not self.canvas or self.canvas.project() is not self.project:
            self.scope_changed()
            return False
        return True

    def mode_changed(self, index):
        requested = self.mode_box.itemData(index)
        self.stop()
        if requested not in ('drive', 'follow') or not self.plugin.client or not self.plugin.pid or self.plugin.closing:
            return
        self.mode = requested
        self.project = self.canvas.project()
        self.mode_box.blockSignals(True)
        self.mode_box.setCurrentIndex(self.mode_box.findData(requested))
        self.mode_box.blockSignals(False)
        self.controls()
        if requested == 'drive':
            self.driver = Driver(self.plugin.client, self.plugin.pid)
            self.local_sids.append(self.driver.sid)
            self.say('正在共享当前视口，仅限此 GeoSpace 工程。')
            self.beat.start()
            self.publish()
        else:
            self.say('请选择一个具体来源；仅移动本地视图，不更改选择集。')
            self.poll.start()
            self.discover()

    def viewport_changed(self, *unused):
        if self.mode == 'drive' and self.held is None and self.active():
            self.debounce.start()

    def share_selection(self):
        if self.mode != 'drive' or not self.active(): return
        try:
            self.held = selection_focus(self.plugin.iface.activeLayer(), self.canvas.mapSettings().transformContext())
        except (ValueError, RuntimeError, QgsCsException) as exc:
            self.say('没有共享新的选择范围：' + str(exc))
            return
        self.controls()
        self.say('已锁定本次选择范围；平移地图或更改选择不会另行发送。')
        self.publish()

    def resume_view(self):
        if self.mode != 'drive' or not self.active(): return
        self.held = None
        self.controls()
        self.say('已恢复共享当前视口。')
        self.publish()

    def publish(self):
        if self.mode != 'drive' or self.writing or not self.active(): return
        driver = self.driver
        try:
            body = self.held or {'kind': 'viewport', 'view': source_view(numbers(self.canvas.extent()),
                                  self.canvas.mapSettings().destinationCrs(), area=True, context=self.canvas.mapSettings().transformContext())}
        except (ValueError, RuntimeError, QgsCsException) as exc:
            self.say('未共享地图：' + str(exc))
            return
        if body == self.last_body and time.monotonic() - self.last_sent < 15:
            return
        self.seq += 1
        payload = dict(body, host='qgis', sequence=self.seq)
        self.writing = True
        def success(_):
            if driver is not self.driver or not self.active(): return
            self.writing = False
            self.last_sent = time.monotonic()
            self.last_body = body
            self.debounce.start()  # A pan or explicit focus may have arrived during HTTP.
        def failure(error):
            if driver is not self.driver or not self.active(): return
            self.writing = False
            # Do not renew sessions after errors in the background or keep presenting
            # a stale viewport after an unsupported/invalid extent or closed session.
            self.stop('共享已停止：' + error + '。请确认工程和视图后重新开启。')
        self.plugin.job(lambda: driver.post(payload), success, failure)

    def choose_source(self, index):
        if self.mode != 'follow' or not self.active(): return
        sid = self.sources.itemData(index)
        self.target = (sid, self.hosts[sid]) if sid in self.hosts and sid not in self.local_sids else None
        self.generation += 1
        self.last_seq, self.last_area, self.reading = 0, None, False
        self.say('正在跟随指定来源，仅移动本地视图。' if self.target else '尚未选择来源。')
        self.discover()

    def discover(self):
        if self.mode != 'follow' or self.reading or not self.active(): return
        gen = self.generation
        client, pid = self.plugin.client, self.plugin.pid
        self.reading = True
        def success(links):
            if gen != self.generation or not self.active(): return
            self.reading = False
            records = {}
            for link in links:
                sid = link.get('session_id')
                if (link.get('host') in HOSTS and isinstance(sid, str) and sid not in self.local_sids
                        and link.get('project_id', pid) == pid):
                    records[sid] = link
            hosts = {sid: rec['host'] for sid, rec in records.items()}
            if self.target and hosts.get(self.target[0]) != self.target[1]:
                self.stop('来源已离开、过期或更换；已停止跟随，不会切换至其他来源。')
                return
            if hosts != self.hosts:
                self.hosts = hosts
                self.sources.clear()
                self.sources.addItem('选择来源（不会自动跟随）', None)
                for sid, host in sorted(hosts.items(), key=lambda item:(item[1], item[0])):
                    self.sources.addItem(f'{HOSTS[host]} · {sid[:8]}', sid)
                    role = Qt.ItemDataRole.ToolTipRole if hasattr(Qt, 'ItemDataRole') else Qt.ToolTipRole
                    self.sources.setItemData(self.sources.count()-1, sid, role)
                if self.target:
                    self.sources.setCurrentIndex(self.sources.findData(self.target[0]))
            if self.target:
                try:
                    self.apply(records[self.target[0]])
                except (ValueError, RuntimeError, QgsCsException) as exc:
                    self.stop('跟随已停止，未能应用范围：' + str(exc))
            elif not hosts:
                self.say('当前工程还没有共享中的地图；请先在另一端开启共享。')
            else:
                self.say('请选择一个具体来源；不会自动跟随。')
        def failure(error):
            if gen != self.generation or not self.active(): return
            self.stop('无法读取来源，已停止跟随：' + error)
        self.plugin.job(lambda: client.map_links(pid), success, failure)

    def apply(self, record):
        seq, kind, bounds = record.get('sequence'), record.get('kind'), record.get('wgs84_extent')
        if type(seq) is not int or seq <= self.last_seq:
            return
        if (kind not in ('viewport', 'selection') or not valid_bounds(bounds, area=True) or
                bounds[0] < -180 or bounds[2] > 180 or bounds[1] < -90 or bounds[3] > 90):
            raise ValueError('来源没有可用的 WGS84 范围。')
        self.last_seq = seq
        area = tuple(bounds)
        if area == self.last_area:  # unchanged heartbeat must not snap the user's canvas back
            return
        dest = self.canvas.mapSettings().destinationCrs()
        require_usable_area(dest, bounds)
        native = in_crs(bounds, QgsCoordinateReferenceSystem('EPSG:4326'), dest, self.canvas.mapSettings().transformContext())
        if not valid_bounds(native, area=True):
            raise ValueError('来源范围投影后为空。')
        self.canvas.setExtent(QgsRectangle(*native))
        self.canvas.refresh()
        self.last_area = area
        self.say('已定位来源的选择范围（未选中或修改本地要素）。' if kind == 'selection' else '已跟随来源的视口。')
