"""Pro 0.2.2: run the actual .pyt with a deliberately narrow ArcPy stand-in.

Optional GEOSPACE_PRO_TEST_DISPOSABLE_URL exercises the real Web proxy and GIS.
The WPF checks below are source contracts, not a native Pro build or GUI test.
"""
import os
import re
import runpy
import sys
import types
import unittest
import uuid
from contextlib import nullcontext
from unittest.mock import patch
import xml.etree.ElementTree as ET

from test_pro_interop import Param, TOOLBOX
from geospace_desktop import Client, DesktopError

URL=os.getenv('GEOSPACE_PRO_TEST_DISPOSABLE_URL')
ns=types.SimpleNamespace


class ProHarness:
    def __init__(self):
        self.sr=ns(factoryCode=32650)
        self.ids={7,42}
        self.rows={7:(500000,3150000,500000,3150000),42:(500700,3151000,500900,3151500),
                   99999:(-10000000,-10000000,10000000,10000000)}  # must never be visited
        self.calls=[]; self.messages=[]; self.published=[]
        self.layer=ns(isFeatureLayer=True,longName='group/private-layer',getSelectionSet=lambda:set(self.ids))
        self.m=ns(URI='private-native-map-id',mapType='MAP',spatialReference=self.sr,listLayers=lambda:[self.layer])
        self.view=ns(map=self.m,camera=ns(mode='MAP',getExtent=lambda:self.ext([500000,3150000,501000,3151600])))
        self.project=ns(activeView=self.view,activeMap=self.m,filePath='C:/private/project.aprx')
        self.arc=ns(Parameter=Param,mp=ns(ArcGISProject=lambda _:self.project),
                    env=ns(isCancelled=False),da=ns(SearchCursor=self.cursor),
                    AddFieldDelimiters=lambda layer,f:'"'+f+'"',Describe=lambda l:ns(OIDFieldName='OID',spatialReference=self.sr),
                    AddMessage=self.messages.append)
        with patch.dict(sys.modules,{'arcpy':self.arc}):
            self.mod=runpy.run_path(str(TOOLBOX))
        self.actual_client=self.mod['PublishMapBounds'].execute.__globals__['Client']
        self.mod['PublishMapBounds'].execute.__globals__['Client']=lambda endpoint:self
    def ext(self,coords):
        return ns(**dict(zip(['XMin','YMin','XMax','YMax'],coords)),spatialReference=self.sr)
    def cursor(self,layer,fields,*,where_clause):
        assert layer is self.layer and fields==['OID@','SHAPE@']
        match=re.fullmatch(r'"OID" IN \(([0-9]+(?:,[0-9]+)*)\)',where_clause)
        assert match, 'an unconstrained cursor would read the whole provider'
        ids=[int(n) for n in match.group(1).split(',')]
        assert len(ids)<=400 and set(ids)<=self.ids
        self.calls.append(tuple(ids))
        return nullcontext([(oid,ns(extent=self.ext(self.rows[oid]))) for oid in ids if oid in self.rows])
    def publish_map_link(self,pid,sid,payload):
        self.published.append((pid,sid,payload));return {}
    def run(self,kind='viewport',name=None,confirm=True,url='http://127.0.0.1:18780',pid='p'):
        task=self.mod['PublishMapBounds']();params=task.getParameterInfo()
        for param,value in zip(params,[url,pid,kind,name,confirm]):param.value=value
        task.execute(params,None)


class ProSingleShot(unittest.TestCase):
    def setUp(self):self.h=ProHarness()
    def test_camera_has_only_bounds_and_a_new_id(self):
        h=self.h;h.run();h.run()
        pid,sid,payload=h.published[0]
        self.assertEqual((pid,uuid.UUID(sid).version),('p',4))
        self.assertNotEqual(h.published[1][1],sid)
        self.assertEqual(payload,{'host':'arcgis-pro','sequence':1,'kind':'viewport',
                                  'view':{'crs':'EPSG:32650','extent':[500000.,3150000.,501000.,3151600.]}})
        self.assertEqual(h.calls,[])
    def test_selection_uses_only_frozen_ids_and_shapes_sends_neither(self):
        h=self.h;h.run('selection',h.layer.longName)
        self.assertEqual(h.calls,[(7,42)])
        self.assertEqual(h.published[0][2],{'host':'arcgis-pro','sequence':1,'kind':'selection','selection_count':2,
                                               'view':{'crs':'EPSG:32650','extent':[500000.,3150000.,500900.,3151500.]}})
        h.ids={7};h.run('selection',h.layer.longName)
        self.assertEqual(h.published[1][2]['view']['extent'],[500000,3150000,500000,3150000])
    def test_listing_does_not_execute_or_publish(self):
        h=self.h
        self.assertIn('PublishMapBounds',[x.__name__ for x in h.mod['Toolbox']().tools])
        tool=h.mod['PublishMapBounds']();p=tool.getParameterInfo()
        self.assertEqual((p[2].filter.list,p[4].value),(['viewport','selection'],False))
        self.assertFalse(h.published)
    def test_reject_without_consent_wrong_scope_and_3d(self):
        h=self.h
        for value in [False,None,'false',0]:
            with self.subTest(value=value),self.assertRaises(DesktopError):h.run(confirm=value)
        for kind in ['other','VIEWPORT']:
            with self.assertRaises(DesktopError):h.run(kind)
        h.view.camera.mode='GLOBAL'
        with self.assertRaisesRegex(DesktopError,'二维'):h.run()
        h.view.camera.mode='MAP';h.project.activeMap=ns(URI='other',mapType='MAP')
        with self.assertRaisesRegex(DesktopError,'二维'):h.run()
        self.assertFalse(h.published)
    def test_unknown_crs_bad_camera(self):
        h=self.h;h.sr.factoryCode=99999
        with self.assertRaisesRegex(DesktopError,'EPSG'):h.run()
        h.sr.factoryCode=4326
        for bbox in ([1,2,1,2],[1,2,float('nan'),7],[170,0,-171,5]):
            h.view.camera.getExtent=lambda:h.ext(bbox)
            with self.assertRaises(DesktopError):h.run()
        self.assertFalse(h.published)
    def test_empty_large_changed_duplicate_or_missing_selection_fails_closed(self):
        h=self.h
        for ids in (set(),set(range(4097))):
            h.ids=ids
            with self.assertRaisesRegex(DesktopError,'4096'):h.run('selection',h.layer.longName)
        self.assertFalse(h.calls)
        h.ids={7,42}
        with self.assertRaisesRegex(DesktopError,'长名称'):h.run('selection','foreign')
        h.m.listLayers=lambda:[h.layer,h.layer]
        with self.assertRaisesRegex(DesktopError,'长名称'):h.run('selection',h.layer.longName)
        h.m.listLayers=lambda:[h.layer];del h.rows[42]
        with self.assertRaisesRegex(DesktopError,'变化'):h.run('selection',h.layer.longName)
        self.assertFalse(h.published)
    def test_cancel_or_active_map_changes_before_post(self):
        h=self.h;h.arc.env.isCancelled=True
        with self.assertRaisesRegex(DesktopError,'取消'):h.run()
        h.arc.env.isCancelled=False
        def change():h.m.URI='new-map';return h.ext([500000,3150000,501000,3152000])
        h.view.camera.getExtent=change
        with self.assertRaisesRegex(DesktopError,'变化'):h.run()
        self.assertFalse(h.published)

    @unittest.skipUnless(URL,'requires a separately launched disposable local Web/GIS service')
    def test_one_shot_real_service_only_arcpy_is_simulated(self):
        h=self.h;h.mod['PublishMapBounds'].execute.__globals__['Client']=Client
        client=Client(URL);pid=client.create_project('Pro one-shot map-link fixture')['id']
        other=client.create_project('Pro map-link isolation fixture')['id'];h.ids={7}
        h.run('selection',h.layer.longName,url=URL,pid=pid)
        records=client.map_links(pid);self.assertEqual(len(records),1)
        r=records[0];self.assertEqual((r['host'],r['kind'],r['selection_count']),('arcgis-pro','selection',1))
        self.assertEqual(r['view'],{'crs':'EPSG:32650','extent':[500000,3150000,500000,3150000]})
        w,s,e,n=r['wgs84_extent'];self.assertAlmostEqual((w+e)/2,117.,places=6)
        self.assertTrue(28<s<n<29);self.assertAlmostEqual(e-w,0.0002,places=8)
        self.assertFalse(client.map_links(other))
        client.close_map_link(pid,r['session_id']);self.assertFalse(client.map_links(pid))
        print('Pro toolbox (ArcPy simulated), real service: EPSG:32650 point -> CRS84',
              r['wgs84_extent'],'selection_count=1; project isolation and close passed')


class ProPanelContract(unittest.TestCase):
    def test_mutually_exclusive_and_default_off(self):
        root=TOOLBOX.parent/'addin';doc=ET.parse(root/'AssistantView.xaml')
        cs=(root/'MapLinkBridge.cs').read_text()
        controls={el.attrib.get('Click'):el for el in doc.iter() if 'Click' in el.attrib}
        self.assertEqual(controls['SendMapSelection'].get('IsEnabled'),'False')
        self.assertIn('DriveMapLink',controls);self.assertIn('FollowMapLink',controls);self.assertIn('OffMapLink',controls)
        self.assertIn('MapSources.SelectedIndex=-1',cs)
        self.assertIn('if(s.Role==MapRole.Drive)await PublishMapLink(s);',cs)
        self.assertIn('else await ApplyMapLink(s);',cs)
        apply=cs.split('async Task ApplyMapLink(MapSession s)',1)[1].split('async Task TickMapLink',1)[0]
        self.assertNotIn('Payload(',apply)
        self.assertIn('==s.Id',apply);self.assertIn('s.LastApplied!=b',apply)
        self.assertIn('CheckOnMct(s); // Do not resolve',apply)
        self.assertIn('s.Scope.View.ZoomTo(e,TimeSpan.Zero)',apply)
        for forbidden in ('SetSelection(','SaveAsync(','SaveEditsAsync(','AddData','SetDefinition('):
            self.assertNotIn(forbidden,cs)
    def test_view_scope_projection_and_selection_only_source(self):
        root=TOOLBOX.parent/'addin';cs=(root/'MapLinkBridge.cs').read_text()
        for part in ['ActiveMapViewChangedEvent.Subscribe','ViewingModeChangedEvent.Subscribe',
                     'ReferenceEquals(MapView.Active,c.View)','MapViewingMode.Map','QueuedTask.Run',
                     'MapSelectionChangedEvent.Subscribe','ReadSelection(s,chosen,generation)',
                     'Interlocked.Read(ref selectionEpoch)!=generation','s.PendingFocus=focus',
                     'selection.Search(new QueryFilter','SubFields=definition.GetShapeField()',
                     'GeometryEngine.Instance.Project','SpatialReferences.WGS84','FromSeconds(20)']:
            self.assertIn(part,cs)
        for forbidden in ('layer.Search(','layer.QueryExtent(','GetObjectIDs(','GetObjectID('):
            self.assertNotIn(forbidden,cs)
        daml=(root/'Config.daml').read_text()
        self.assertIn('desktopVersion="3.0.0"',daml);self.assertIn('version="0.2.2"',daml)
        self.assertIn('<Version>0.2.2</Version>',(root/'GeoSpace.Pro.csproj').read_text())


if __name__=='__main__':unittest.main()
