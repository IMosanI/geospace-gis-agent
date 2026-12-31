"""Explicit trusted built-in loader, with stable legacy catalog order."""
from .vector import definitions as vector_definitions, module_definition as vector_module
from .catalog import definitions as catalog_definitions, module_definition as catalog_module
from .vector_operations import definitions as operation_definitions, module_definition as operation_module


def definitions():
    vector = vector_definitions()
    catalog = catalog_definitions()
    return [vector[0], catalog[0], *vector[1:], *operation_definitions()]


def module_definitions():
    """The composition entry point for developer-approved modules."""
    from ..raster_tools import module_definitions as raster_modules
    from ..cartography import module_definition as map_module
    from ..terrain_tools import module_definition as terrain_module
    from ..spectral_tools import module_definition as spectral_module
    from ..qgis_processing import module_definition as qgis_module
    from ..database import module_definition as database_module
    from ..python_gis import module_definition as python_module
    from ..earthengine.tools import module_definition as earthengine_module
    from .localization import localize_definition
    from ..project_analysis import extend
    return [localize_definition(extend(value)) for value in [earthengine_module(), python_module(), database_module(), vector_module(), catalog_module(), operation_module(), *raster_modules(), map_module(), terrain_module(), spectral_module(), qgis_module()]]
