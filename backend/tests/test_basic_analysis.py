import math
import json
from pathlib import Path
import tempfile
import unittest
import numpy as np
from pyproj import Transformer
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from shapely.geometry import Point, LineString, Polygon, box, mapping, shape
from shapely.ops import unary_union
from app.coordinates import transform
from pydantic import ValidationError

from app.builtin_modules import basic_analysis as vector
from app import basic_rasters as raster
from app.data import describe_collection
from app.raster_core import describe, opened, band_values
from app.registry import dispatch, list_tools
from app.schemas import GeoContext
from app.store import Store

BACK=Transformer.from_crs(32648,4326,always_xy=True).transform
FORWARD=Transformer.from_crs(4326,32648,always_xy=True).transform
def local(geometry):return transform(BACK,geometry)
def feature(geometry,properties=None):return {'type':'Feature','geometry':json.loads(json.dumps(mapping(geometry))),'properties':properties or {}}
def collection(*features):return {'type':'FeatureCollection','features':list(features)}
EMPTY=collection()
MODELS={name:model for name,_,_,model in vector.TOOLS}

def vrun(name,source,overlay=None,**params):
    data=MODELS[name](source={'kind':'dataset','id':'a'},**({'overlay':{'kind':'dataset','id':'b'}} if overlay is not None else {}),**params)
    return vector.calculate(name,data,source,overlay)

def output_shape(result):return unary_union([shape(f['geometry']) for f in result['features']])

class VectorAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.left=collection(feature(box(105,30,105.02,30.02),{'key':'A','value':3}))
        self.right=collection(feature(box(105.01,30.01,105.03,30.03),{'key':'B','value':7}))

    def test_overlay_partition_and_attributes(self):
        a=shape(self.left['features'][0]['geometry']);b=shape(self.right['features'][0]['geometry'])
        for name,expected in [('overlay_intersection',a.intersection(b)),('union',a.union(b)),('identity',a),('symmetric_difference',a.symmetric_difference(b))]:
            with self.subTest(name=name):
                result=vrun(name,self.left,self.right)
                self.assertLess(output_shape(result).symmetric_difference(expected).area,1e-12)
                overlap=[f for f in result['features'] if f['properties']['_gs_left_index']==0 and f['properties']['_gs_right_index']==0]
                if name!='symmetric_difference':self.assertEqual(overlap[0]['properties']['right__value'],7)

    def test_union_handles_overlap_inside_a_layer_and_holes(self):
        hole=Polygon([(105,30),(105.04,30),(105.04,30.04),(105,30.04)],holes=[[(105.01,30.01),(105.03,30.01),(105.03,30.03),(105.01,30.03)]])
        left=collection(feature(hole,{'k':1}),feature(box(105.02,30.02,105.05,30.05),{'k':2}))
        result=vrun('union',left,self.right)
        expected=unary_union([hole,shape(left['features'][1]['geometry']),shape(self.right['features'][0]['geometry'])])
        self.assertLess(output_shape(result).symmetric_difference(expected).area,1e-12)

    def test_empty_overlay_has_correct_set_semantics(self):
        self.assertFalse(vrun('overlay_intersection',self.left,EMPTY)['features'])
        for name in ['union','identity','symmetric_difference']:
            self.assertAlmostEqual(output_shape(vrun(name,self.left,EMPTY)).area,output_shape(self.left).area)

    def test_spatial_join_first_all_and_left(self):
        points=collection(feature(Point(105.015,30.015),{'value':1}),feature(Point(106,31),{'value':2}))
        zones=collection(*self.left['features'],*self.right['features'])
        result=vrun('spatial_join',points,zones,predicate='within',match_mode='all')
        self.assertEqual(len(result['features']),3)
        self.assertEqual([f['properties']['_gs_join_count'] for f in result['features']],[2,2,0])
        first=vrun('spatial_join',points,zones,join_type='inner')
        self.assertEqual(len(first['features']),1)
        self.assertEqual(first['features'][0]['properties']['right__key'],'A')

    def test_attribute_join_preserves_scalar_types_and_null_semantics(self):
        left=collection(*[feature(Point(105,30),{'k':value}) for value in [1,'1',True,None]])
        right=collection(*[feature(Point(105,30),{'k':value,'v':index}) for index,value in enumerate([1,'1',True,1,None])])
        result=vrun('attribute_join',left,right,target_field='k',join_field='k',match_mode='all')
        self.assertEqual(len(result['features']),5)
        self.assertEqual([f['properties']['_gs_join_count'] for f in result['features']],[2,2,1,1,0])

    def test_location_selection_and_disjoint_empty(self):
        source=collection(feature(Point(105.015,30.015)),feature(Point(106,31)))
        self.assertEqual(len(vrun('select_location',source,self.left,predicate='within')['features']),1)
        self.assertEqual(len(vrun('select_location',source,self.left,predicate='within',invert=True)['features']),1)
        self.assertEqual(len(vrun('select_location',source,EMPTY,predicate='disjoint')['features']),2)

    def test_merge_keeps_schema_and_avoids_reserved_field_collision(self):
        source=collection(feature(Point(105,30),{'_gs_source_layer':'original','a':1}))
        result=vrun('merge',source,self.right)
        self.assertEqual(len(result['features']),2)
        field=result['metadata']['source_layer_field']
        self.assertNotEqual(field,'_gs_source_layer')
        self.assertEqual(result['features'][0]['properties']['_gs_source_layer'],'original')
        self.assertEqual(result['features'][1]['properties'][field],1)

    def test_summary_frequency_and_group_dissolve(self):
        data=collection(*[feature(box(105+i*.001,30,105+(i+1)*.001,30.001),{'group':'A','v':v}) for i,v in enumerate([2,4,None])])
        row=vrun('summary',data,field='v',group_field='group')['rows'][0]
        self.assertEqual((row['feature_count'],row['count'],row['sum'],row['mean'],row['std']),(3,2,6,3,1))
        result=vrun('dissolve_field',data,group_field='group')
        self.assertEqual(len(result['features']),1)
        self.assertEqual(result['features'][0]['properties'],{'group':'A'})
        values=collection(*[feature(Point(105,30),{'v':v}) for v in [1,'1',True,None]])
        self.assertEqual(len(vrun('frequency',values,field='v')['rows']),4)

    def test_invalid_summary_and_missing_field_rejected(self):
        with self.assertRaises(ValueError):vrun('summary',self.left,field='key')
        with self.assertRaises(ValueError):vrun('frequency',self.left,field='missing')
        self.assertEqual(vrun('summary',EMPTY,field='v')['rows'],[])

    def test_summarize_points_counts_boundary_and_keeps_original_fields(self):
        zones=collection(feature(box(105,30,105.02,30.02),{'_gs_count':999}))
        points=collection(feature(Point(105.01,30.01),{'v':2}),feature(Point(105,30.01),{'v':4}))
        result=vrun('summarize_within',zones,points,field='v')
        fields=result['metadata']['statistics_fields'];props=result['features'][0]['properties']
        self.assertEqual((props[fields['count']],props[fields['sum']],props[fields['mean']]),(2,6,3))
        self.assertEqual(props['_gs_count'],999)

    def test_nearest_metric_and_same_layer_excludes_self(self):
        a=collection(feature(local(Point(500000,3300000))))
        b=collection(feature(local(Point(500030,3300040))))
        result=vrun('near',a,b);fields=result['metadata']['nearest_fields']
        self.assertAlmostEqual(result['features'][0]['properties'][fields['distance_m']],50,places=5)
        limited=vrun('near',a,b,maximum_distance=10.)
        self.assertIsNone(limited['features'][0]['properties'][fields['distance_m']])
        same=collection(*a['features'],*b['features'])
        data=vector.Near(source={'kind':'dataset','id':'a'},overlay={'kind':'dataset','id':'a'})
        output=vector.calculate('near',data,same,same)
        self.assertEqual([f['properties'][fields['near_index']] for f in output['features']],[1,0])

    def test_nearest_duplicate_geometries_are_zero_distance(self):
        data=collection(feature(Point(105,30)),feature(Point(105,30)))
        model=vector.Near(source={'kind':'dataset','id':'a'},overlay={'kind':'dataset','id':'a'})
        result=vector.calculate('near',model,data,data);fields=result['metadata']['nearest_fields']
        self.assertEqual([f['properties'][fields['near_index']] for f in result['features']],[1,0])
        self.assertEqual(result['features'][0]['properties'][fields['distance_m']],0)

    def test_simplify_smooth_and_boundary(self):
        line=collection(feature(local(LineString([(500000,3300000),(500050,3300000.1),(500100,3300000)])),{'v':1}))
        simplified=vrun('simplify',line,tolerance=1.)
        self.assertEqual(len(simplified['features'][0]['geometry']['coordinates']),2)
        smoothed=vrun('smooth',self.left,iterations=2)
        self.assertGreater(len(smoothed['features'][0]['geometry']['coordinates'][0]),5)
        self.assertTrue(shape(smoothed['features'][0]['geometry']).is_valid)
        boundary=vrun('boundary',self.left)
        self.assertEqual(boundary['features'][0]['geometry']['type'],'LineString')

    def test_vertices_and_points_along_line(self):
        self.assertEqual(len(vrun('extract_vertices',self.left)['features']),4)
        source=collection(feature(local(LineString([(500000,3300000),(500100,3300000)]))))
        result=vrun('points_along',source,spacing=25.)
        self.assertEqual(len(result['features']),5)
        distances=[f['properties']['_gs_distance_m'] for f in result['features']]
        np.testing.assert_allclose(distances,[0,25,50,75,100],atol=1e-6)

    def test_grid_voronoi_and_delaunay(self):
        source=collection(feature(local(box(500000,3300000,500100,3300100))))
        result=vrun('create_grid',source,cell_size=50.)
        self.assertEqual(len(result['features']),4)
        points=collection(*[feature(local(Point(x,y)),{'site':i}) for i,(x,y) in enumerate([(500000,3300000),(500100,3300000),(500100,3300100),(500000,3300100)])])
        cells=vrun('voronoi',points,padding=10.)
        self.assertEqual(len(cells['features']),4)
        self.assertEqual({f['properties']['site'] for f in cells['features']},{0,1,2,3})
        self.assertEqual(len(vrun('delaunay',points)['features']),2)

    def test_ring_buffers_are_disjoint_and_metric(self):
        source=collection(feature(local(Point(500000,3300000))))
        result=vrun('multiple_ring_buffer',source,distances=[10.,20.])
        rings=[transform(FORWARD,shape(f['geometry'])) for f in result['features']]
        self.assertEqual(len(rings),2)
        self.assertLess(rings[0].intersection(rings[1]).area,1e-6)
        self.assertAlmostEqual(rings[1].area/(math.pi*300),1,delta=.001)

    def test_inside_point_is_inside_a_concave_polygon(self):
        polygon=Polygon([(105,30),(105.03,30),(105.03,30.01),(105.01,30.01),(105.01,30.03),(105,30.03)])
        result=vrun('representative_point',collection(feature(polygon)))
        self.assertTrue(polygon.contains(shape(result['features'][0]['geometry'])))

    def test_metric_restriction_and_output_budget(self):
        with self.assertRaises(ValueError):vrun('near',self.left,collection(feature(Point(120,30))))
        with self.assertRaises(ValueError):vrun('create_grid',self.left,cell_size=.01)
        for params in [{'distances':[10,5]},{'distances':[True,10]},{'distances':[10,10]}]:
            with self.assertRaises(ValidationError):vector.Rings(source={'kind':'dataset','id':'a'},**params)


class RasterAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=Store(Path(self.temp.name)/'state.sqlite3')
        data=np.array([[1,2,3],[4,-9999,6],[7,8,9]],dtype='float32')
        self.reference=self.add_raster(data,scale=2,offset=10)

    def add_raster(self,values,scale=1,offset=0):
        data=np.asarray(values,dtype='float32');data=data[None] if data.ndim==2 else data
        with MemoryFile() as memory:
            with memory.open(driver='GTiff',width=data.shape[2],height=data.shape[1],count=data.shape[0],dtype='float32',crs='EPSG:32648',transform=from_origin(500000,3300300,100,100),nodata=-9999) as ds:
                ds.write(data);ds.scales=(scale,)*data.shape[0];ds.offsets=(offset,)*data.shape[0]
            blob=memory.read()
        descriptor=describe(blob,'Fixture');self.store.save_raster(descriptor,blob)
        return {'kind':'raster','id':descriptor.id}

    def add_vector(self,data):
        descriptor=describe_collection('Zones',data);self.store.save_dataset(descriptor,data)
        return {'kind':'dataset','id':descriptor.id}

    def run_tool(self,name,**params):
        model=next(model for operation,_,_,model in raster.TOOLS if operation==name)
        return raster.execute(name,model(source=self.reference,**params),self.store)

    def read_output(self,result):
        with opened(result.raster[1]) as ds:
            values,valid=band_values(ds,1);return values,valid,ds.transform

    def test_calculator_applies_calibration_once_and_keeps_nodata(self):
        result=self.run_tool('calculator',expression='B1*2+1')
        values,valid,_=self.read_output(result)
        self.assertEqual(values[0,0],25);self.assertEqual(values[2,2],57)
        self.assertFalse(valid[1,1]);self.assertEqual(int(valid.sum()),8)
        self.assertEqual(result.raster[0].bands[0].scale,1)

    def test_calculator_condition_and_malicious_syntax(self):
        result=self.run_tool('calculator',expression='where(B1>20,B1,0)')
        values,valid,_=self.read_output(result)
        self.assertEqual(values[0,0],0);self.assertTrue(valid[0,0]);self.assertEqual(values[2,2],28)
        for expression in ["__import__('os').system('id')",'B1.__class__','B99+1','[B1]*100000','B1[0]','sum(B1)','B1+']:
            with self.subTest(expression=expression),self.assertRaises(ValueError):raster.parse_expression(expression,1)

    def test_calculator_zero_denominator_becomes_nodata(self):
        result=self.run_tool('calculator',expression='B1/(B1-12)')
        _,valid,_=self.read_output(result)
        self.assertFalse(valid[0,0]);self.assertEqual(int(valid.sum()),7)

    def test_reclassification_boundaries_and_unmatched_policy(self):
        result=self.run_tool('reclassify',breaks=[12.,20.,28.],new_values=[1.,2.])
        values,valid,_=self.read_output(result)
        self.assertEqual((values[0,0],values[2,2]),(1,2));self.assertEqual(int(valid.sum()),8)
        kept=self.run_tool('reclassify',breaks=[14.,24.],new_values=[99.],unmatched='keep')
        values,valid,_=self.read_output(kept)
        self.assertEqual((values[0,0],values[0,1],values[2,2]),(12,99,28))
        masked=self.run_tool('reclassify',breaks=[14.,24.],new_values=[99.])
        self.assertEqual(int(self.read_output(masked)[1].sum()),5)

    def test_focal_statistics_match_independent_neighborhood_values(self):
        for method,expected in [('mean',20),('sum',160),('count',8),('min',12),('max',28),('range',16),('std',math.sqrt(30))]:
            with self.subTest(method=method):
                result=self.run_tool('focal',statistic=method);values,valid,_=self.read_output(result)
                self.assertTrue(valid[1,1]);self.assertAlmostEqual(values[1,1],expected,places=5)
        result=self.run_tool('focal',ignore_nodata=False)
        self.assertFalse(self.read_output(result)[1].any())

    def test_resample_preserves_crs_and_requested_resolution(self):
        result=self.run_tool('resample',cell_size=150.,resampling='nearest')
        values,valid,affine=self.read_output(result)
        self.assertEqual(values.shape,(2,2));self.assertEqual((affine.a,affine.e),(150,-150))
        self.assertEqual(result.raster[0].crs,'EPSG:32648');self.assertEqual(values[0,0],12)

    def test_clip_mask_preserves_original_grid_and_masks(self):
        polygon=local(box(500000,3300100,500200,3300300))
        reference=self.add_vector(collection(feature(polygon)))
        result=self.run_tool('clip_mask',mask=reference)
        values,valid,affine=self.read_output(result)
        self.assertEqual((affine.a,affine.e),(100,-100));self.assertEqual(int(valid.sum()),3)
        self.assertEqual(sorted(values[valid].tolist()),[12,14,18])
        self.assertEqual(len(result.sources),2)

    def test_zonal_statistics_support_overlaps_and_empty_zones(self):
        polygon=local(box(500000,3300000,500300,3300300))
        outside=local(box(501000,3300000,501100,3300100))
        reference=self.add_vector(collection(feature(polygon,{'name':'A'}),feature(polygon,{'name':'B'}),feature(outside,{'name':'C'})))
        artifact,parents=self.run_tool('zonal',zones=reference);fields=artifact['metadata']['statistics_fields']
        self.assertEqual([f['properties'][fields['count']] for f in artifact['features']],[8,8,0])
        self.assertEqual(artifact['features'][0]['properties'][fields['mean']],20)
        self.assertEqual(len(parents),2)

    def test_polygonize_excludes_nodata_and_keeps_integer_classes(self):
        artifact,_=self.run_tool('polygonize')
        self.assertEqual(len(artifact['features']),8)
        self.assertEqual({f['properties']['value'] for f in artifact['features']},{12,14,16,18,22,24,26,28})
        values=collection(*artifact['features']);self.assertTrue(all(shape(f['geometry']).is_valid for f in values['features']))

    def test_polygonize_diagonal_connectivity_is_valid(self):
        self.reference=self.add_raster([[1,0],[0,1]])
        four,_=self.run_tool('polygonize',connectivity=4);eight,_=self.run_tool('polygonize',connectivity=8)
        self.assertEqual((len(four['features']),len(eight['features'])),(4,2))
        self.assertTrue(all(shape(f['geometry']).is_valid for f in eight['features']))

    def test_parameter_validation(self):
        for params in [{'breaks':[2.,1.],'new_values':[1.]},{'breaks':[1.,2.,3.],'new_values':[1.]},{'breaks':[True,2.],'new_values':[1.]}]:
            with self.assertRaises(ValidationError):raster.Reclassify(source=self.reference,**params)
        with self.assertRaises(ValidationError):raster.Focal(source=self.reference,window_size=4)
        with self.assertRaises(ValueError):self.run_tool('resample',cell_size=.001)

    def test_new_tools_dispatch_and_atomic_raster_persistence(self):
        self.assertEqual(len(list_tools()),94)
        record=dispatch('raster.calculator',{'source':self.reference,'expression':'B1+1'},self.store,GeoContext())
        self.assertEqual(record.status,'succeeded')
        artifact,_=self.store.get_artifact(record.artifact_id)
        self.assertEqual(artifact['type'],'RasterResult')
        self.assertIsNotNone(self.store.get_raster(artifact['raster']['id']))
        reference=self.add_vector(collection(feature(Point(105,30),{'value':2}),feature(Point(105.01,30),{'value':4})))
        record=dispatch('vector.summary',{'source':reference,'field':'value'},self.store,GeoContext())
        artifact,_=self.store.get_artifact(record.artifact_id)
        self.assertEqual(artifact['rows'][0]['mean'],3)

if __name__=='__main__':unittest.main()
