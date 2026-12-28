"""Native QGIS dock/GUI-thread tests. Optional live mode uses a seeded disposable Web service.

Standalone: QT_QPA_PLATFORM=offscreen /usr/bin/python3 integrations/desktop/tests/test_qgis_result_gallery.py -v
Optionally GEOSPACE_QGIS_GALLERY_ZIP is an installable plugin archive; the live test requires
GEOSPACE_QGIS_GALLERY_ORIGIN and GEOSPACE_QGIS_GALLERY_PROJECT. The fixture project should
have a completed cartographic task (PNG preview + asset), a published vector or raster,
and a completed numeric report. No model credentials are used or data sent by this test.
GEOSPACE_QGIS_GALLERY_SCREENSHOTS, if set, stores captures from this *real* project.
"""
import base64
from copy import deepcopy
import importlib
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
import zipfile

from test_qgis_interop import QgsApplication, Recorder, stage_plugin, output
if QgsApplication:
    from qgis.PyQt.QtCore import QBuffer, QByteArray, QIODevice, Qt
    from qgis.PyQt.QtGui import QImage
    from qgis.core import QgsProject
    from test_qgis_interop import Iface


def rows(pid='p'):
    ref={'kind':'artifact','id':'artifact-2','version':'sha256:'+'2'*64}
    return [
        {'task_id':'map-1','tool_id':'map.compose','name':'研究区分布图','status':'succeeded','kind':'map',
         'artifact_id':'art-map','format':'png','preview_path':f'/v1/projects/{pid}/assistant-results/map-1/preview.png',
         'download_path':f'/v1/projects/{pid}/assistant-results/map-1/asset/png','metrics':[{'label':'要素','value':3,'unit':'个'}]},
        {'task_id':'stat-1','tool_id':'raster.stats','name':'水体统计','status':'succeeded','kind':'report','artifact_id':'stat',
         'metrics':[{'label':'有效像元数','value':40},{'label':'数据说明','value':'<单位>'}]},
        {'task_id':'buffer-1','tool_id':'vector.buffer','name':'缓冲结果','kind':'vector','status':'succeeded',
         'artifact_id':'artifact-2','output_layer_id':'layer-2','resource':ref},
        {'task_id':'queued-1','tool_id':'vector.buffer','name':'等待处理','kind':'task','status':'queued'},
        {'task_id':'failed-1','tool_id':'raster.threshold','name':'失败任务','kind':'task','status':'failed'}]


class CatalogClient(Recorder):
    def __init__(self,png):
        super().__init__();self.cards=rows();self.requests=[];self.png=png;self.project_name='p'
        self.hold=Event();self.hold.set();self.started=Event()
        self.session={'messages':[],'status':'idle','configured':True}
    def api(self, method, path):
        self.requests.append((method,path))
        if self.cards is None:raise RuntimeError('catalog not supported')
        return {'project_id':self.project_name,'results':deepcopy(self.cards),'truncated':False}
    def request(self, path, body):
        self.requests.append((path,body['path']))
        self.started.set();self.hold.wait(3)
        return {'encoding':'base64','status':200,'media_type':'image/png','data':base64.b64encode(self.png).decode()}
    def snapshot(self,pid):return dict(self.session,project_id=pid)
    def projects(self):return [{'name':'水体演示工程','id':'p'}]


@unittest.skipUnless(QgsApplication,'requires PyQGIS and a native Qt event loop')
class Gallery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.staged=tempfile.TemporaryDirectory(prefix='geospace-gallery-test-')
        archive=os.getenv('GEOSPACE_QGIS_GALLERY_ZIP')
        if archive:
            assert 'geospace' not in sys.modules,'run packaged acceptance in a separate process'
            with zipfile.ZipFile(archive) as z:
                for info in z.infolist():
                    path=PurePosixPath(info.filename)
                    if path.parts[0]!='geospace' or '..' in path.parts or chr(92) in info.filename:raise ValueError('unexpected plugin member')
                    if path.suffix not in ('.py','.txt'):continue
                    dest=Path(cls.staged.name).joinpath(*path.parts);dest.parent.mkdir(exist_ok=True,parents=True)
                    with z.open(info) as src,dest.open('xb') as out:shutil.copyfileobj(src,out)
        else:stage_plugin(cls.staged.name)
        sys.path.insert(0,cls.staged.name)
        QgsApplication.setPrefixPath(os.getenv('QGIS_PREFIX_PATH','/usr'),True)
        cls.app=QgsApplication.instance() or QgsApplication([],True);cls.app.initQgis()
        cls.module=importlib.import_module('geospace.plugin')
        cls.ui=importlib.import_module('geospace.assistant_ui')
        cls.contract=importlib.import_module('geospace.result_contract')

    @classmethod
    def tearDownClass(cls):sys.path.remove(cls.staged.name);cls.staged.cleanup()

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.replace=patch.object(Path,'home',return_value=Path(self.tmp.name));self.replace.start()
        self.iface=Iface();self.iface.window.resize(1024,830)
        self.p=self.module.GeoSpacePlugin(self.iface);self.p.initGui();self.p.action.trigger()
        self.g=self.p.gallery
        image=QImage(32,24,QImage.Format_RGB32);image.fill(0xff188376)
        buf=QByteArray();q=QBuffer(buf);q.open(QIODevice.WriteOnly);image.save(q,'PNG')
        self.c=CatalogClient(bytes(buf));self.c.rows=[output(2)]
        self.until(lambda:self.p.dock.isVisible())
    def tearDown(self):
        self.c.hold.set();self.p.unload();self.app.processEvents()
        self.iface.set_layer(None);self.iface.canvas.stopRendering();QgsProject.instance().clear()
        self.iface.window.close();self.iface.window.deleteLater();self.app.processEvents()
        self.replace.stop();self.tmp.cleanup()
    def until(self, cond, timeout=12):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            self.app.processEvents()
            if cond():return
            time.sleep(.012)
        self.fail('timeout: '+self.p.status.text()+' / '+self.g.notice.text()+' / '+self.g.hint.text())
    def select(self,task):
        self.g.items.setCurrentRow(next(i for i,v in enumerate(self.g.rows) if v['task']==task))
        self.app.processEvents()
    def start(self):
        with patch.object(self.module,'Client',lambda _:self.c):self.p.connect_button.click()
        self.until(lambda:self.p.pid=='p' and not self.g.busy and len(self.g.rows)==5)
        self.p.tabs.setCurrentIndex(1);self.until(lambda:not self.g.busy)

    def test_disconnected_empty_failure_and_project_boundaries(self):
        self.assertFalse(self.p.send_button.isEnabled());self.assertFalse(self.g.reload.isEnabled())
        self.assertFalse(self.p.auto.isChecked());self.assertFalse(self.p.share.isChecked())
        self.start();self.c.cards=[];self.g.reload.click();self.until(lambda:not self.g.busy)
        self.assertIn('还没有',self.g.notice.text());self.assertFalse(self.g.frame.isVisible())
        self.c.cards=rows();self.c.project_name='other';self.g.reload.click();self.until(lambda:not self.g.busy)
        self.assertFalse(self.g.rows);self.assertIn('未能读取',self.g.notice.text())
        self.g.scope.setCurrentIndex(1);self.until(lambda:not self.g.busy)
        self.assertEqual([r['layer'] for r in self.g.rows],['layer-2'])
        self.assertTrue(self.g.load.isVisible());self.assertFalse(self.g.preview.isVisible())
        self.p.select_project(None,None)
        self.assertFalse(self.g.rows);self.assertFalse(self.g.frame.isVisible())
    def test_native_card_controls_open_bound_task_and_real_map_copy(self):
        self.start()
        self.assertEqual(self.g.current()['task'],'map-1')
        self.assertNotIn('正在连接',self.p.status.text())
        self.assertEqual(len([pair for pair in self.c.requests if pair[0].startswith('/')]),0)
        self.select('stat-1');self.assertIn('有效像元数   40',self.g.metric.text());self.assertIn('<单位>',self.g.metric.text())
        self.assertEqual(self.g.metric.textFormat(),self.ui.PLAIN);self.assertFalse(self.g.load.isVisible());self.assertFalse(self.g.save.isVisible())
        with patch.object(self.ui.QDesktopServices,'openUrl',return_value=True) as opener:
            self.g.web.click()
            url=urlsplit(opener.call_args.args[0].toString())
            self.assertEqual((url.netloc,parse_qs(url.query)),('127.0.0.1:18780',{'workspace':['tasks'],'project':['p'],'task':['stat-1']}))
        self.select('failed-1');self.assertFalse(self.g.load.isVisible());self.assertIn('失败',self.g.hint.text())
        self.select('queued-1');self.assertFalse(self.g.preview.isVisible());self.assertIn('等待',self.g.hint.text())
        self.select('buffer-1');self.assertTrue(self.g.load.isVisible());self.assertEqual(self.c.downloads,0)
        self.g.load.click();self.until(lambda:len(QgsProject.instance().mapLayers())==1)
        native=next(iter(QgsProject.instance().mapLayers().values()))
        self.assertTrue(native.readOnly());self.assertEqual(native.featureCount(),2)
        self.g.load.click();self.assertEqual(self.c.downloads,1)
    def test_map_png_and_new_file_save_no_overwrite_stale_delivery(self):
        self.start();self.g.preview.click();self.until(lambda:self.g.image.isVisible())
        self.assertFalse(self.g.image.pixmap().isNull())
        self.g.reload.click();self.until(lambda:not self.g.busy);self.assertTrue(self.g.image.isVisible())
        dest=Path(self.tmp.name)/'test.png'
        with patch.object(self.ui.QFileDialog,'getSaveFileName',return_value=(str(dest),'PNG')):
            self.g.save.click();self.until(lambda:dest.exists())
            self.assertEqual(dest.read_bytes(),self.c.png);self.g.save.click();self.assertIn('已存在',self.g.hint.text())
        self.c.hold.clear();self.c.started.clear();self.g.preview.click();self.until(lambda:self.c.started.is_set())
        self.select('stat-1');self.c.hold.set();self.until(lambda:not self.p.jobs)
        self.assertFalse(self.g.image.isVisible());self.assertEqual(self.g.current()['task'],'stat-1')
        self.p.select_project(None,None);self.assertFalse(self.g.image.isVisible())
    def test_unavailable_files_and_resource_rebindings_have_no_action(self):
        rs=rows();rs[0]['preview_path']='/v1/projects/b/assistant-results/map-1/preview.png'
        rs[0]['download_path']=None;rs[2]['resource']=dict(rs[2]['resource'],id='replaced')
        self.c.cards=rs;self.start()
        self.assertFalse(self.g.preview.isVisible());self.assertFalse(self.g.save.isVisible())
        self.select('buffer-1');self.assertFalse(self.g.load.isVisible())
        self.assertEqual(self.c.downloads,0)
    def test_questions_only_allow_parameters_in_workbench_and_no_stale_draft(self):
        self.start();self.p.tabs.setCurrentIndex(0)
        self.p.text.setPlainText('请核对网格');self.assertTrue(self.p.send_button.isEnabled())
        self.c.session.update(status='running',pending_question={'project_id':'p','title':'单位用米吗？'})
        self.p.poll();self.until(lambda:self.p.question.isVisible());self.assertIn('单位用米吗',self.p.chat_hint.text())
        self.assertFalse(self.p.send_button.isEnabled())
        self.p.select_project(self.c,'other');self.assertFalse(self.p.text.toPlainText());self.assertFalse(self.p.question.isVisible())
    def test_285px_dock_keeps_work_area_accessible(self):
        self.start();self.p.dock.setFloating(True);self.p.dock.resize(285,580);self.app.processEvents()
        for i in range(3):
            self.p.tabs.setCurrentIndex(i);self.app.processEvents()
            scroll=self.p.tabs.widget(i)
            self.assertLessEqual(scroll.widget().width(),scroll.viewport().width()+1, f'horizontal clipping in tab {i}')
        self.assertLessEqual(self.p.dock.width(),285)
    @unittest.skipUnless(os.getenv('GEOSPACE_QGIS_GALLERY_ORIGIN') and os.getenv('GEOSPACE_QGIS_GALLERY_PROJECT'),'requires seeded disposable Web/GIS')
    def test_live_web_proxy_seeded_project(self):
        pid=os.environ['GEOSPACE_QGIS_GALLERY_PROJECT']
        self.p.url.setText(os.environ['GEOSPACE_QGIS_GALLERY_ORIGIN']);self.p.connect_button.click()
        self.until(lambda:self.p.projects.findData(pid)>=0)
        self.p.projects.setCurrentIndex(self.p.projects.findData(pid));self.p.tabs.setCurrentIndex(1)
        self.until(lambda:self.p.pid==pid and not self.g.busy and self.g.rows)
        chosen=next(r for r in self.g.rows if r['kind']=='map' and r['preview'] and r['download'])
        self.select(chosen['task']);self.g.preview.click();self.until(lambda:self.g.image.isVisible())
        self.p.dock.setFloating(True);self.p.dock.resize(420,925)
        self.until(lambda:not self.p.jobs and not self.g.busy)
        self.assertNotIn('正在连接',self.p.status.text())
        for _ in range(4):self.app.processEvents();time.sleep(.035)

        target=os.getenv('GEOSPACE_QGIS_GALLERY_SCREENSHOTS')
        if target:
            out=Path(target);out.mkdir(parents=True,exist_ok=True)
            self.assertTrue(self.p.dock.grab().save(str(out/'qgis-map.png')))
        saved=Path(self.tmp.name)/('published.'+chosen['format'])
        with patch.object(self.ui.QFileDialog,'getSaveFileName',return_value=(str(saved),'*')):
            self.g.save.click();self.until(lambda:saved.is_file());self.assertGreater(saved.stat().st_size,128)
        stat=next(r for r in self.g.rows if r['kind']=='report' and r['metrics'])
        self.select(stat['task']);self.assertTrue(self.g.metric.isVisible());self.assertFalse(self.g.load.isVisible())
        for _ in range(4):self.app.processEvents();time.sleep(.035)
        if target:self.assertTrue(self.p.dock.grab().save(str(out/'qgis-report.png')))
        spatial=next(r for r in self.g.rows if r['layer'])
        self.select(spatial['task']);self.g.load.click()
        self.until(lambda:any(v.customProperty('geospace/layer')==spatial['layer'] for v in QgsProject.instance().mapLayers().values()))
        print('Real QGIS loaded',spatial['kind'],'; native metrics:',stat['metrics'],'; preview original format:',chosen['format'],'saved',saved.stat().st_size,'bytes')
        self.p.disconnect();self.assertFalse(self.g.rows);self.assertFalse(self.g.frame.isVisible())


if __name__=='__main__':unittest.main()
