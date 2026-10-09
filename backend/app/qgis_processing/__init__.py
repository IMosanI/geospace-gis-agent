"""QGIS generic adapter is a startup module with one uniform service tool."""
from ..modules import ModuleDefinition
from ..registry import Registration
from ..schemas import GeoModuleSpec,GeoToolSpec
from .models import QgisRunInput

def run(data,store):
    from .executor import execute
    return execute(data,store)

def module_definition():
    spec=GeoToolSpec(id='qgis.run',name='QGIS Processing algorithm',description='Execute an installed native spatial algorithm through its inspected geospace_execution contract. Bind versioned project resources; output files are allocated by the service, spatial results enter the project. Algorithm catalog size is not execution proof.',version='1.0.0',input_schema=QgisRunInput.model_json_schema(),output_kind='FeatureCollection|RasterResult',output_media_type='application/json')
    reg=Registration(spec,QgisRunInput,run,(),reference_lists=('sources','rasters'),reference_types={'rasters':'raster'},eligibility=lambda primary,secondary:False,provider='qgis')
    return ModuleDefinition(GeoModuleSpec(id='qgis.processing',name='QGIS Processing adapter',description='Controlled resource-bound native algorithms',version='1.0.0',tool_ids=[spec.id]),(reg,))
