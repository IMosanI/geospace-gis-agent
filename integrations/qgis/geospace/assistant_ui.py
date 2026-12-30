"""Native Qt dock chrome and typed result inspector, not a remote HTML surface."""
from datetime import datetime
from html import escape
from pathlib import Path
from urllib.parse import urlencode

from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QImage, QPixmap
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFrame,
                                 QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                                 QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QTabWidget,
                                 QTextBrowser, QVBoxLayout, QWidget)
from qgis.core import QgsApplication

from .map_link import MapLink
from .result_contract import KINDS, STATES, catalog, map_bytes, published_cards, txt

POLICY = getattr(QSizePolicy, 'Policy', QSizePolicy)
PLAIN = getattr(Qt, 'TextFormat', Qt).PlainText
USER = getattr(Qt, 'ItemDataRole', Qt).UserRole
OFF = getattr(Qt, 'ScrollBarPolicy', Qt).ScrollBarAlwaysOff

# Leave input, selection, focus, disabled states and all secondary text to the
# host palette (including dark/high-contrast QGIS themes).
STYLE = """
QFrame#gsHeader {background:#153f46;border:0;border-radius:8px;}
QLabel#gsBrand {color:#a3e6d2;font-weight:600;font-size:10px;letter-spacing:1px;}
QLabel#gsTitle {color:#ffffff;font-size:20px;font-weight:700;}
QLabel#gsConnection {background:#23565e;color:#e3fff7;border-radius:8px;padding:3px 8px;font-weight:600;}
QLabel#gsSection {font-weight:700;font-size:15px;}
QFrame#gsCard {border:1px solid palette(mid);border-radius:6px;}
QScrollArea#gsScroll {border:0;}
QPushButton#gsPrimary:enabled {background:#146858;color:white;border:1px solid #146858;border-radius:4px;padding:4px 10px;}
QPushButton#gsPrimary:focus {border:2px solid palette(highlight);}
QLabel#gsMeta {font-size:11px;}
"""
DISPLAY_KINDS = dict(KINDS, spatial='已发布空间成果')
ICONS = {'spatial':'mIconPolygonLayer.svg','map':'mActionNewLayout.svg','raster':'mIconRaster.svg','vector':'mIconPolygonLayer.svg',
         'report':'mActionOpenTable.svg','document':'mIconFile.svg','task':'mActionHistory.svg'}


def tip(value):
    """QToolTip uses auto-rich-text detection; never let a server name supply markup."""
    return '<qt>'+escape(str(value)).replace('\n','<br>')+'</qt>'


class StatusLabel(QLabel):
    def setText(self,value):
        super().setText(str(value));self.setAccessibleDescription(str(value));self.setToolTip(tip(value))


def label(value='', name='', wrap=True):
    item = QLabel(value)
    item.setTextFormat(PLAIN)
    item.setWordWrap(wrap)
    item.setSizePolicy(POLICY.Ignored, POLICY.Minimum)
    if name: item.setObjectName(name)
    return item


def action(layout, caption, fn, tip='', primary=False):
    item = QPushButton(caption)
    item.setAccessibleName(caption)
    # Platform QPushButton styles often request at least 80 px even for two
    # characters. Keep text + native padding, not three 80px minima in a dock.
    item.setMinimumWidth(item.fontMetrics().horizontalAdvance(caption)+16)
    item.setSizePolicy(POLICY.Preferred,POLICY.Fixed)
    if tip: item.setToolTip(tip)
    if primary: item.setObjectName('gsPrimary')
    item.clicked.connect(lambda _checked=False:fn())
    layout.addWidget(item)
    return item


def line(layout):
    row = QHBoxLayout()
    row.setSpacing(5); layout.addLayout(row)
    return row


def page(tabs, caption):
    scroll = QScrollArea()
    scroll.setObjectName('gsScroll')
    scroll.setFrameShape(getattr(QFrame,'Shape',QFrame).NoFrame)
    scroll.setHorizontalScrollBarPolicy(OFF)
    scroll.setWidgetResizable(True)
    body = QWidget()
    layout = QVBoxLayout(body)
    layout.setContentsMargins(7,9,7,7); layout.setSpacing(6)
    scroll.setWidget(body); tabs.addTab(scroll, caption)
    return layout


def compact_list(name, height):
    widget = QListWidget()
    widget.setAccessibleName(name)
    widget.setMinimumWidth(0)
    widget.setSizePolicy(POLICY.Ignored, POLICY.Preferred)
    widget.setHorizontalScrollBarPolicy(OFF)
    widget.setTextElideMode(getattr(Qt, 'TextElideMode', Qt).ElideRight)
    widget.setMinimumHeight(height);widget.setMaximumHeight(height+22)
    return widget


def build(p):
    root = QWidget()
    root.setStyleSheet(STYLE)
    rail = QVBoxLayout(root); rail.setContentsMargins(8,7,8,6); rail.setSpacing(7)
    p.dock.setWidget(root); p.dock.setMinimumWidth(245)
    header = QFrame(); header.setObjectName('gsHeader')
    hero = QVBoxLayout(header); hero.setContentsMargins(12,8,12,10); hero.setSpacing(2)
    eyebrow = line(hero)
    eyebrow.addWidget(label('GEOSPACE   /   QGIS', 'gsBrand'),1)
    p.connection = label('未连接','gsConnection',False)
    p.connection.setSizePolicy(POLICY.Maximum, POLICY.Preferred); eyebrow.addWidget(p.connection)
    hero.addWidget(label('空间分析助手','gsTitle'))
    rail.addWidget(header)
    chooser = line(rail)
    chooser.addWidget(QLabel('工程'))
    p.projects = QComboBox()
    p.projects.setSizePolicy(POLICY.Ignored,POLICY.Preferred)
    p.projects.setMinimumWidth(45)
    p.projects.setAccessibleName('GIS工程')
    chooser.addWidget(p.projects,1)
    p.connect_button = action(chooser,'连接',p.connect,'连接至「联动」中指定的本机 GeoSpace 服务')
    p.tabs = QTabWidget()
    p.tabs.setAccessibleName('助手分区')
    p.tabs.setDocumentMode(True)
    rail.addWidget(p.tabs, 1)
    chat = page(p.tabs,'对话')
    chat.addWidget(label('分析对话','gsSection'))
    p.chat_hint = label('先连接本机 GeoSpace，选择工程后描述分析目标。')
    chat.addWidget(p.chat_hint)
    p.messages = QTextBrowser()
    p.messages.setAccessibleName('本工程的分析对话记录')
    p.messages.setOpenLinks(False);p.messages.setOpenExternalLinks(False)
    p.messages.setMinimumHeight(72);p.messages.setSizePolicy(POLICY.Ignored,POLICY.Expanding)
    chat.addWidget(p.messages,1)
    p.question = action(chat,'在工作台确认分析参数',lambda:p.open_web('assistant'))
    p.question.hide()
    p.text = QPlainTextEdit();p.text.setAccessibleName('GIS分析请求')
    p.text.setPlaceholderText('输入分析目标、数据和单位…')
    p.text.setMaximumHeight(76);p.text.setMinimumHeight(49)
    chat.addWidget(p.text)
    controls = line(chat)
    p.send_button = action(controls,'发送',p.send,'发送当前草稿到此工程的 GIS 助手',True)
    p.stop_button = action(controls,'停止',p.stop,'停止助手回复；已提交的 GIS 任务需在工作台单独取消')
    p.model_button = action(controls,'模型草稿',p.model,'仅填入待编辑的分析模型请求；不会自动发送或运行')
    p.show_gallery = action(chat,'查看工程成果',lambda:p.tabs.setCurrentIndex(1))
    p.gallery = ResultGallery(p,page(p.tabs,'成果'))
    link = page(p.tabs,'联动')
    link.addWidget(label('服务与工程','gsSection'))
    p.url = QLineEdit('http://127.0.0.1:18780')
    p.url.setAccessibleName('GeoSpace 本机服务地址')
    link.addWidget(p.url)
    settings = line(link)
    p.disconnect_button = action(settings,'断开连接',p.disconnect)
    p.create_button = action(settings,'新建工程',p.create)
    p.web_button = action(link,'打开工作台',lambda:p.open_web(None))
    link.addWidget(label('桌面共享','gsSection'))
    link.addWidget(label('默认关闭。共享上下文不传属性值或文件；发送图层快照是另一个操作。'))
    p.share = QCheckBox('共享桌面上下文（只读）')
    p.share.setToolTip('仅共享图层及字段名、坐标系、选择数量和范围。不传属性值、路径、要素或像元；切换工程或隐藏面板后关闭。')
    p.share.toggled.connect(p.toggle_share);link.addWidget(p.share)
    p.map_link = MapLink(p,link)
    snaps = line(link)
    p.upload_button = action(snaps,'发送活动图层',lambda:p.upload(False))
    p.selection_button = action(snaps,'仅发送选择集',lambda:p.upload(True))
    link.addWidget(label('工程图层','gsSection'))
    link.addWidget(label('包括原始输入；与「成果」中的分析产物不同。'))
    p.results = compact_list('全部工程图层',76);link.addWidget(p.results)
    layers = line(link)
    p.layers_button = action(layers,'刷新图层',p.refresh_layers)
    p.load_button = action(layers,'回载所选图层',p.load_result,'下载新的本地副本；不覆盖已有数据')
    p.mcp_toggle = QCheckBox('允许本机 MCP 控制当前 QGIS 工程')
    p.mcp_toggle.setToolTip('允许同一系统用户的本机应用读取图层、传送数据快照、修改选择与样式、创建和导出布局。关闭面板或切换工程时断开。')
    p.mcp_toggle.toggled.connect(p.remote.setChecked)
    p.remote.toggled.connect(lambda _:p.mcp_toggle.setChecked(p.remote.isChecked()))
    link.addWidget(p.mcp_toggle)
    p.auto = QCheckBox('自动回载新空间成果')
    p.auto.setToolTip('仅关注当前工程启用后新完成且已发布的空间成果；不回灌历史、不覆盖已有图层、不移动视图。')
    p.auto.toggled.connect(p.toggle_auto);link.addWidget(p.auto)
    p.review_button = action(link,'在工作台审查 / 运行模型',lambda:p.open_web('model'))
    link.addStretch(1)
    p.status = StatusLabel()
    p.status.setTextFormat(PLAIN);p.status.setWordWrap(True)
    p.status.setSizePolicy(POLICY.Ignored,POLICY.Minimum)
    p.status.setText('先启动独立 GeoSpace，再连接工程。')
    p.status.setAccessibleName('操作状态')
    p.status.setMaximumHeight(2*p.status.fontMetrics().lineSpacing()+8)
    rail.addWidget(p.status)
    p.tabs.currentChanged.connect(lambda i:p.gallery.refresh() if i==1 else None)
    p.text.textChanged.connect(p.update_controls)
    p.results.currentRowChanged.connect(lambda _:p.update_controls())
    p.projects.currentIndexChanged.connect(p.change)


class ResultGallery:
    """Master/detail with fixed host actions. Only text and PNG enter widgets."""
    def __init__(self, plugin, layout):
        self.p = plugin
        self.rows, self.serial, self.busy, self.selection = [], 0, False, 0
        title = line(layout)
        title.addWidget(label('任务与成果','gsSection'),1)
        self.reload = action(title,'刷新',self.refresh)
        picker=line(layout)
        picker.addWidget(QLabel('范围'))
        self.scope=QComboBox();self.scope.setAccessibleName('成果范围')
        self.scope.setSizePolicy(POLICY.Ignored,POLICY.Preferred)
        self.scope.addItem('分析任务与报告','tasks')
        self.scope.addItem('已发布空间图层（含模型输出）','published')
        picker.addWidget(self.scope,1)
        self.notice = label()
        layout.addWidget(self.notice)
        self.items = compact_list('本工程任务与成果',111);layout.addWidget(self.items)
        self.frame=QFrame(); self.frame.setObjectName('gsCard')
        self.frame.setSizePolicy(POLICY.Preferred,POLICY.Maximum)
        card=QVBoxLayout(self.frame);card.setContentsMargins(10,9,10,10);card.setSpacing(5)
        card.setAlignment(getattr(Qt,'AlignmentFlag',Qt).AlignTop)
        self.kind=label('','gsMeta');card.addWidget(self.kind)
        self.title=label('','gsSection');card.addWidget(self.title)
        self.meta=label();card.addWidget(self.meta)
        # Actions stay on screen when an image opens; large previews never
        # push the primary action below the document they operate on.
        self.load=action(card,'回载到 QGIS 地图',self.add,'校验资源版本后添加只读副本，定位到成果',True)
        files=line(card)
        self.preview=action(files,'预览专题图',self.show_preview,'读取该任务的 PNG 缩略图，不改变地图')
        self.save=action(files,'另存成图',self.save_map,'将原图保存到新文件；不打开文件')
        self.web=action(card,'在工作台查看此任务',self.open_task)
        self.metric=label();self.metric.setAccessibleName('真实成果指标');card.addWidget(self.metric)
        self.image=QLabel()
        self.image.setAlignment(getattr(Qt,'AlignmentFlag',Qt).AlignCenter)
        self.image.setSizePolicy(POLICY.Ignored,POLICY.Fixed)
        self.image.setAccessibleName('专题图 PNG 预览')
        card.addWidget(self.image)
        self.hint=label();card.addWidget(self.hint)
        layout.addWidget(self.frame);layout.addStretch(1)
        self.items.currentRowChanged.connect(self.show_detail)
        self.scope.currentIndexChanged.connect(self.scope_changed)

    def scope_changed(self,*unused):
        self.reset()
        self.refresh()


    def reset(self):
        self.serial+=1;self.selection+=1;self.busy=False;self.rows=[]
        self.items.clear();self.items.hide();self.frame.hide()
        self.reload.setEnabled(bool(self.p.pid));self.scope.setEnabled(bool(self.p.pid))
        self.notice.setText('选择工程后可以查看分析任务、统计报告与专题图。' if not self.p.pid else '打开「成果」或刷新以读取本工程的记录。')
        self.p.show_gallery.setText('查看工程成果')
        self.p.tabs.setTabText(1,'成果')

    def refresh(self):
        pid,client=self.p.pid,self.p.client
        if not pid or self.busy or self.p.closing: return
        gen=self.serial;published=self.scope.currentData()=='published'
        self.busy=True;self.reload.setEnabled(False);self.notice.setToolTip('')
        self.notice.setText('正在读取当前工程的成果…')
        def done(value):
            if gen != self.serial:return
            previous=self.current()
            old=(previous['task'] or previous['layer']) if previous else None
            self.rows,truncated=value
            self.items.blockSignals(True);self.items.clear()
            for r in self.rows:
                item=QListWidgetItem(QgsApplication.getThemeIcon('/'+ICONS[r['kind']]),r['name']+'\n'+DISPLAY_KINDS[r['kind']]+'  ·  '+STATES[r['status']])
                item.setData(USER,r['task'] or r['layer']);item.setToolTip(tip(r['name']+'\n'+STATES[r['status']]))
                self.items.addItem(item)
            if self.rows:self.items.setCurrentRow(next((i for i,r in enumerate(self.rows) if (r['task'] or r['layer'])==old),0))
            self.items.blockSignals(False)
            self.busy=False;self.reload.setEnabled(True)
            n=len(self.rows)
            self.items.setVisible(bool(n))
            if published:
                self.notice.setText(('已发布 '+str(n)+' 个可回载空间图层'+('（仅显示前 200 个）' if truncated else '，含最终模型输出。')) if n else '没有可回载的已发布空间成果。原始输入请到「联动」查看。')
            else:self.notice.setText(('显示最近 '+str(n)+' 条（仅最近一页）' if truncated else '当前工程 · '+str(n)+' 条任务记录') if n else '这个工程还没有分析任务。运行一次分析后，回到这里刷新。')
            self.p.show_gallery.setText('查看工程成果')
            self.p.tabs.setTabText(1,'成果')
            if previous!=self.current() or not self.current():
                self.show_detail()
        def failed(msg):
            if gen != self.serial:return
            self.reset()
            self.notice.setText('未能读取空间图层。请检查连接后刷新。' if published else '未能读取分析目录。请检查服务版本或连接后刷新，或切换到「已发布空间图层」。')
            self.notice.setToolTip(tip(txt(msg,350)))
        self.p.job(lambda:(published_cards if published else catalog)(client,pid),done,failed)

    def current(self):
        i=self.items.currentRow()
        return self.rows[i] if 0<=i<len(self.rows) else None

    def show_detail(self,*unused):
        self.selection+=1
        r=self.current();self.frame.setVisible(bool(r));self.image.clear();self.image.hide()
        if not r:return
        self.kind.setText(DISPLAY_KINDS[r['kind']]+'   /   '+STATES[r['status']])
        self.title.setText(r['name'])
        when=''
        if r['updated']:
            try: when=datetime.fromisoformat(r['updated'].replace('Z','+00:00')).astimezone().strftime('%m-%d %H:%M %Z')
            except (ValueError,OverflowError):pass
        self.meta.setText('  ·  '.join(v for v in [r['tool'],when] if v))
        self.meta.setVisible(bool(self.meta.text()));self.meta.setToolTip(r['task'] or r['layer'] or '')
        self.metric.setText('\n'.join(a+'   '+b+(' '+u if u else '') for a,b,u in r['metrics']))
        self.metric.setVisible(bool(r['metrics']))
        self.hint.setText({'running':'任务正在运行，未生成可用成果。','queued':'等待处理；未生成可用成果。','cancelling':'正在取消；不能回载。','cancelled':'任务已取消，没有可回载的结果。','failed':'执行失败；可到工作台查看任务记录。'}.get(r['status']) or
                          ('已发布空间成果。回载会创建本地副本。' if r['layer'] else
                           '空间结果未发布，或工程图层已重绑；不能回载此版本。' if r['kind'] in ('vector','raster') else
                           '仅预览 PNG；另存原图不会自动打开文件。' if r['kind']=='map' and (r['preview'] or r['download']) else
                           '非图层成果，不会添加到地图。' if r['kind'] in ('report','document','map') else '此任务没有可展示的成果文件。'))
        self.web.setText('在工作台查看此任务' if r['task'] else '在工作台打开工程')
        self.load.setVisible(bool(r['layer']));self.preview.setVisible(r['preview']);self.save.setVisible(r['download'])
        self.preview.setEnabled(True);self.save.setEnabled(True)
        if r['download']:self.save.setText('另存 '+r['format'].upper())

    def add(self):
        r=self.current()
        if not r or not r['layer']:return
        # Do not infer binding from a name or an input layer at the same index.
        # download_layer checks the frozen ref before and after retrieval.
        known=next((l for l in self.p.layers if l.get('id')==r['layer'] and l.get('resource')==r['ref']),{})
        self.p.fetch_layer({'id':r['layer'],'name':known.get('name') or r['name'],'resource':dict(r['ref']),
                            'style':known.get('style') or r.get('style') or {}})

    def open_task(self):
        r=self.current()
        if r and self.p.pid:
            if not r['task']:self.p.open_web(None);return
            link=self.p.client.origin+'/?'+urlencode({'workspace':'tasks','project':self.p.pid,'task':r['task']})
            if not QDesktopServices.openUrl(QUrl(link)):self.hint.setText('未能打开本机浏览器。')

    def file_action(self, preview, destination=None):
        p,r,seen=self.p,self.current(),self.selection
        if not r:return
        client,pid=p.client,p.pid;btn=self.preview if preview else self.save
        btn.setEnabled(False)
        self.hint.setText('正在读取 PNG 预览…' if preview else '正在读取专题图原件…')
        def done(data):
            if self.selection!=seen:return
            btn.setEnabled(True)
            if preview:
                # QImage is instantiated only on GUI thread and only as PNG.
                img=QImage.fromData(data,'PNG')
                if img.isNull():
                    self.hint.setText('缩略图不可读；原始文件未被打开。');return
                w=max(120,min(500,self.frame.width()-28))
                target=img.scaled(w,160,getattr(Qt,'AspectRatioMode',Qt).KeepAspectRatio,getattr(Qt,'TransformationMode',Qt).SmoothTransformation)
                self.image.setPixmap(QPixmap.fromImage(target));self.image.show()
                self.hint.setText('工程内的 PNG 预览；不代表原始分辨率。')
            else:
                # Never replace an existing document or auto-open active content.
                created=False
                try:
                    with destination.open('xb') as out:
                        created=True;out.write(data)
                    self.hint.setText('已保存：'+destination.name)
                except OSError as exc:
                    if created:
                        try:destination.unlink()
                        except OSError:pass
                    self.hint.setText('未能保存到新文件：'+str(exc))
        def failed(msg):
            if self.selection==seen:btn.setEnabled(True);self.hint.setText('读取失败，可重试：'+txt(msg,200))
        p.job(lambda:map_bytes(client,pid,r,preview),done,failed)

    def show_preview(self):self.file_action(True)

    def save_map(self):
        r=self.current()
        if not r or not r['download']:return
        fmt=r['format'];seen=self.selection
        name,_=QFileDialog.getSaveFileName(self.p.dock,'专题图另存为新文件（不覆盖）','geospace-map.'+fmt,fmt.upper()+' (*.'+fmt+')')
        if not name or seen!=self.selection:return
        f=Path(name)
        if f.suffix.lower()!='.'+fmt:
            self.hint.setText('请输入 .'+fmt+' 后缀，以免文件格式与后缀不符。');return
        if f.exists():
            self.hint.setText('该文件已存在。请选择新文件名，不覆盖已有成果。');return
        self.file_action(False,f)
