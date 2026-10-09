"""PostGIS capabilities register through the same controlled module contract."""
from ..modules import ModuleDefinition
from ..registry import Registration
from ..schemas import GeoModuleSpec,GeoToolSpec
from .models import ConnectionInput,TableInput,QueryInput,ExportInput
from .broker import execute

def module_definition():
    items=[
        ('db.status','数据库连接状态',ConnectionInput,'Read metadata and credential availability for a project connection. No credentials enter task input.'),
        ('db.tables','浏览空间表',ConnectionInput,'List registered PostGIS geometry/geography tables and their geometry type and SRID.'),
        ('db.table_info','空间表信息',TableInput,'Read fields, primary keys, row count and WGS84 spatial extent for a registered spatial table.'),
        ('db.query','数据库只读查询',QueryInput,'Execute one bounded readonly PostgreSQL SELECT through a restricted SQL policy; returns a table result.'),
        ('db.export','空间表导入地图',ExportInput,'Read a bounded snapshot of a registered spatial table with an optional WHERE condition; transform to WGS84 and publish a project layer.'),
    ]
    registrations=[]
    for id,name,model,description in items:
        spec=GeoToolSpec(id=id,name=name,description=description,version='1.0.0',input_schema=model.model_json_schema(),output_kind='FeatureCollection' if id=='db.export' else 'DatasetSummary',output_media_type='application/geo+json' if id=='db.export' else 'application/json')
        registrations.append(Registration(spec,model,execute,('connection',),reference_types={'connection':'connection'},provider='postgis'))
    return ModuleDefinition(GeoModuleSpec(id='data.postgis',name='PostGIS database adapter',description='Project connections, bounded readonly queries and spatial snapshots; credentials stay in the parent GIS service',version='1.0.0',tool_ids=[reg.spec.id for reg in registrations]),tuple(registrations))
