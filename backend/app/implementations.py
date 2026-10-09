"""Logical capabilities select replaceable, host-independent GIS implementations."""
from .registry import ToolError


def choose(tool_id, implementation_id, default_handler, data):
    if tool_id=='qgis.run':
        if implementation_id not in (None,'qgis'):raise ToolError('QGIS generic execution requires the qgis implementation')
        from .providers.qgis import executable
        if executable() is None:raise ToolError('QGIS implementation is unavailable',503)
        return default_handler,'qgis'
    if implementation_id in (None, "python"):
        return default_handler, "python"
    if implementation_id != "qgis" or tool_id != "vector.buffer":
        raise ToolError("implementation is not registered for this tool")
    from .providers.qgis import executable, metric_buffer
    if executable() is None:
        raise ToolError("QGIS implementation is unavailable", 503)
    if data.source is None:
        raise ToolError("QGIS metric buffer currently requires a source layer")
    return metric_buffer, "qgis"


def list_implementations():
    from .registry import list_tools
    from .providers.qgis import executable
    result = [{"id": "python", "tool_id": t.id, "available": True, "version": t.version,
               "location": "gis-service", "input_form": "registered_schema"} for t in list_tools() if t.id!='qgis.run']
    result.append({"id": "qgis", "tool_id": "vector.buffer", "available": executable() is not None,
                   "location": "gis-service", "input_form": "source_layer", "algorithm_id": "native:buffer",
                   "crs_policy": "regional_utm", "segments_per_quadrant": 32})
    if any(t.id=='qgis.run' for t in list_tools()):result.append({'id':'qgis','tool_id':'qgis.run','available':executable() is not None,'location':'gis-service','input_form':'installed_parameter_contract'})
    return result
