"""Small selection/viewport metadata only. Call on the QGIS GUI thread."""
import math
import re
import uuid

from qgis.core import Qgis, QgsRasterLayer, QgsVectorLayer

# Names are user-editable; never publish a provider URI, path, URI query or connection string.
_UNSAFE = re.compile(r'[/\\@?#]|(?:dbname|host|user(?:name)?|password|pwd|api[_-]?key|token)\s*[=:]|^[A-Za-z]:', re.I)
_SIMPLE_ID = re.compile(r'^[A-Za-z0-9-]{1,128}$')
_VERSION = re.compile(r'^[A-Za-z0-9:._-]{1,128}$')
_CRS = re.compile(r'^[A-Za-z][A-Za-z0-9_.-]{1,20}:\d{1,12}$')


def label(value, fallback, limit=96):
    value = str(value or '').strip()
    if (not value or _UNSAFE.search(value) or value.lower().startswith(('bearer ', 'basic ')) or
            any(not (c.isalnum() or c in " _-.()（）[]+·–—") for c in value)):
        return fallback
    return value[:limit]


def authority(crs):
    value = crs.authid() if crs and crs.isValid() else ''
    return value if _CRS.fullmatch(value) else None


def native_ref(layer, project_id, origin):
    """Map *read-only results* to a source snapshot. Never bind a mutable selection."""
    if (str(layer.customProperty('geospace/project', '')) != project_id or
            str(layer.customProperty('geospace/origin', '')) != origin):
        return None, None
    if isinstance(layer, QgsVectorLayer) and (layer.isEditable() or not layer.readOnly()):
        return None, None
    layer_id = str(layer.customProperty('geospace/layer', ''))
    version = str(layer.customProperty('geospace/version', ''))
    if _SIMPLE_ID.fullmatch(layer_id) and _VERSION.fullmatch(version):
        return layer_id, version
    return None, None


def read_context(iface, project_id, session_id, origin):
    # Do not access .source(), provider URIs, selectedFeatureIds(), getFeatures(), or pixels here.
    layer = iface.activeLayer()
    layer_info = None
    if layer is not None:
        is_vector = isinstance(layer, QgsVectorLayer)
        fields = []
        if is_vector:
            available = layer.fields()
            for i in range(min(32, available.count())):
                field = available.at(i)
                clean = label(field.name(), '', 80)
                if clean:
                    fields.append({'name': clean, 'type': label(field.typeName(), 'unknown', 32)})
        # External providers may need a slow database or network scan to count; omit rather than blocking.
        count = layer.featureCount() if is_vector and layer.providerType() == 'memory' else None
        gs_id, version = native_ref(layer, project_id, origin)
        layer_info = {
            'id': uuid.uuid5(uuid.UUID(session_id), layer.id()).hex,
            'name': label(layer.name(), '活动图层'),
            'kind': 'vector' if is_vector else 'raster' if isinstance(layer, QgsRasterLayer) else 'other',
            'crs': authority(layer.crs()), 'fields': fields,
            'feature_count': count if count is not None and count >= 0 else None,
            'selected_count': layer.selectedFeatureCount() if is_vector else None,
            'geospace_layer_id': gs_id, 'geospace_resource_version': version,
        }
    canvas = iface.mapCanvas()
    extent = canvas.extent()
    bounds = [extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum()]
    crs = authority(canvas.mapSettings().destinationCrs())
    view = None
    if crs and all(math.isfinite(n) for n in bounds) and bounds[0] < bounds[2] and bounds[1] < bounds[3]:
        view = {'crs': crs, 'extent': bounds}
    return {'host': 'qgis', 'host_version': Qgis.QGIS_VERSION.split('-')[0],
            'active_layer': layer_info, 'view': view,
            'capabilities': ['selection-summary', 'view-extent', 'result-load', 'saved-model']}
