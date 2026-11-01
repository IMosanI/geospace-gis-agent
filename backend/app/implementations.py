"""Logical capabilities select replaceable, host-independent GIS implementations."""
from .registry import ToolError


def choose(tool_id, implementation_id, default_handler, data):
    from .registry import get_registration
    registration=get_registration(tool_id)
    provider=registration.provider if registration else "python"
    if provider=='earthengine':
        if implementation_id not in (None,provider):raise ToolError('implementation is not registered for this tool')
        from .earthengine.engine import configuration
        config=configuration()
        if not config['project_configured'] or not config['sdk_available']:raise ToolError('Earth Engine未配置项目或可选SDK，请检查服务端GEE配置。',503)
    if implementation_id=='arcpy':
        from .arcpy_engine.bridge import TOOLS,executable,handler
        if tool_id not in TOOLS:raise ToolError('ArcPy implementation is not registered for this tool')
        if executable() is None:raise ToolError('ArcPy implementation is not configured',503)
        if tool_id=='vector.buffer' and data.source is None:raise ToolError('ArcPy buffer requires a project source layer')
        return handler(tool_id),'arcpy'
    if provider=="qgis":
        if implementation_id not in (None,"qgis"):raise ToolError("implementation is not registered for this tool")
        from .providers.qgis import executable
        if executable() is None:raise ToolError("QGIS implementation is unavailable",503)
        return default_handler,"qgis"
    if implementation_id in (None,provider):
        return default_handler,provider
    if implementation_id != "qgis" or tool_id != "vector.buffer":
        raise ToolError("implementation is not registered for this tool")
    from .providers.qgis import executable, metric_buffer
    if executable() is None:
        raise ToolError("QGIS implementation is unavailable", 503)
    if data.source is None:
        raise ToolError("QGIS metric buffer currently requires a source layer")
    return metric_buffer, "qgis"


def list_implementations(store=None):
    from .registry import list_tools,get_registration
    from .extensions import tool_enabled
    from .providers.qgis import executable
    result = [{"id": get_registration(t.id).provider, "tool_id": t.id, "available": True, "version": t.version,
               "location": "gis-service", "input_form": "registered_schema"} for t in list_tools(store) if t.id!='qgis.run']
    from .earthengine.engine import configuration
    config=configuration()
    for entry in result:
        if entry['id']=='earthengine':entry['available']=config['project_configured'] and config['sdk_available']
    from .arcpy_engine.bridge import TOOLS,executable as arcpy_executable
    result.extend({'id':'arcpy','tool_id':id,'available':arcpy_executable() is not None,'execution_verified':False,'location':'gis-service','input_form':'registered_schema','license_required':'ArcGIS Pro','version':next(t.version for t in list_tools(store) if t.id==id)} for id in TOOLS if any(t.id==id for t in list_tools(store)))
    result.append({"id": "qgis", "tool_id": "vector.buffer", "available": executable() is not None,
                   "location": "gis-service", "input_form": "source_layer", "algorithm_id": "native:buffer",
                   "crs_policy": "regional_utm", "segments_per_quadrant": 32})
    if any(t.id=='qgis.run' for t in list_tools(store)):result.append({'id':'qgis','tool_id':'qgis.run','available':executable() is not None,'location':'gis-service','input_form':'installed_parameter_contract'})
    from .browser_tasks import CONTRACTS
    for engine in CONTRACTS:
        result.extend({'id':engine['id'],'tool_id':tool_id,'available':True,'version':tool_version,'location':'browser','engine_version':engine['version'],'requires_workbench':True,'input_form':'project_resources'} for tool_id,tool_version in engine['tools'].items())
    return [entry for entry in result if tool_enabled(entry['tool_id'], store, implementation_id=entry['id'])]
