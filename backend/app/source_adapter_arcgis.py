"""Controlled protocol adapter."""
import re
from urllib.parse import quote, urlsplit
from .data import check_crs
from .schemas import SourceCollection
from .source_support import SourceError, _url, _count, _text, _ogc_bbox, _arc_bbox, _next
from .source_support import PAGE_SIZE
MAX_PAGES = 10

class ArcgisAdapter:
    kind = "arcgis_features"
    name = "ArcGIS FeatureServer"
    description = "Anonymous bounded WGS84 feature snapshots."
    version = "1.0.0"

    def discover(self, context, root):
        budget = context.budget
        if not root.endswith("/FeatureServer"):
            raise SourceError("ArcGIS endpoint must be a FeatureServer root", 422)
        body = context.http.get_json(_url(root, "", {"f": "json"}), budget)
        items = body.get("layers")
        if not isinstance(items, list):
            raise SourceError("source service returned invalid feature layers")
        candidates = []
        for item in items:
            if not isinstance(item, dict) or type(item.get("id")) is not int or item["id"] < 0:
                raise SourceError("source service returned an invalid layer ID")
            if item.get("type", "Feature Layer") != "Feature Layer":
                continue
            candidates.append(SourceCollection(id=str(item["id"]), title=_text(item.get("name"), str(item["id"])),
                                               description=_text(item.get("description"), limit=2000) or None,
                                               bbox=_arc_bbox(item), geometry_type=_text(item.get("geometryType"), limit=100) or None))
        truncated = len(candidates) > 100
        return candidates, truncated

    def fetch(self, context, source, request):
        budget = context.budget
        if not re.fullmatch(r"0|[1-9][0-9]*", request.collection_id):
            raise SourceError("invalid ArcGIS layer ID", 422)
        layer = source.endpoint + "/" + request.collection_id
        metadata = context.http.get_json(_url(layer, "", {"f": "json"}), budget)
        if metadata.get("type") != "Feature Layer" or "Query" not in _text(metadata.get("capabilities"), limit=2000).split(","):
            raise SourceError("ArcGIS layer does not support feature queries")
        formats = _text(metadata.get("supportedQueryFormats"), limit=2000).lower().replace(" ", "").split(",")
        if "geojson" not in formats:
            raise SourceError("ArcGIS layer does not support GeoJSON queries")
        oid = metadata.get("objectIdField")
        if not isinstance(oid, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", oid):
            raise SourceError("ArcGIS layer does not expose a safe object ID field")
        fields = metadata.get("fields")
        if not isinstance(fields, list) or not any(isinstance(field, dict) and field.get("name") == oid and field.get("type") == "esriFieldTypeOID" for field in fields):
            raise SourceError("ArcGIS layer has invalid object ID metadata")
        record_limit = _count(metadata.get("maxRecordCount"), "maxRecordCount")
        if record_limit == 0:
            raise SourceError("ArcGIS layer has no usable record limit")
        advanced = metadata.get("advancedQueryCapabilities", {})
        if not isinstance(advanced, dict):
            raise SourceError("ArcGIS layer has invalid query capabilities")
        pagination = advanced.get("supportsPagination", False)
        if type(pagination) is not bool:
            raise SourceError("ArcGIS layer has invalid pagination capabilities")
        if advanced.get("supportsOrderBy", True) is not True:
            raise SourceError("ArcGIS layer does not support ordered queries")
        params = {"where": "1=1"}
        if request.bbox is not None:
            params.update(geometry=",".join(str(x) for x in request.bbox), geometryType="esriGeometryEnvelope",
                          inSR="4326", spatialRel="esriSpatialRelIntersects")
        count_body = context.http.get_json(_url(layer, "/query", {**params, "f": "json", "returnCountOnly": "true"}), budget)
        count = _count(count_body.get("count"), "count")
        if count > request.max_features:
            raise SourceError("complete source query exceeds max_features", 413)
        if count == 0:
            return [], 0
        page_size = min(PAGE_SIZE, record_limit)
        if not pagination and count > page_size:
            raise SourceError("ArcGIS layer cannot paginate this complete query")
        features, ids, last_oid = [], set(), None
        for page_number in range(1, MAX_PAGES + 1):
            batch_size = min(page_size, count - len(features))
            query = {**params, "f": "geojson", "outSR": "4326", "returnGeometry": "true",
                     "returnZ": "false", "returnM": "false", "outFields": "*",
                     "orderByFields": oid + " ASC", "resultRecordCount": batch_size}
            if pagination:
                query["resultOffset"] = len(features)
            page = context.http.get_json(_url(layer, "/query", query), budget)
            if page.get("type") != "FeatureCollection":
                raise SourceError("ArcGIS query must return a FeatureCollection")
            try:
                check_crs(page)
            except ValueError:
                raise SourceError("ArcGIS query returned a non-WGS84 CRS") from None
            collection_props = page.get("properties", {})
            if collection_props is not None and not isinstance(collection_props, dict):
                raise SourceError("ArcGIS query returned invalid collection properties")
            nested_transfer = (collection_props or {}).get("exceededTransferLimit", False)
            transfer = page.get("exceededTransferLimit", nested_transfer)
            if "exceededTransferLimit" in page and "exceededTransferLimit" in (collection_props or {}) and transfer != nested_transfer:
                raise SourceError("ArcGIS query returned conflicting transfer limits")
            if type(transfer) is not bool or type(nested_transfer) is not bool:
                raise SourceError("ArcGIS query returned an invalid transfer limit")
            batch = page.get("features")
            if not isinstance(batch, list) or not batch or len(batch) > batch_size:
                raise SourceError("ArcGIS query returned an incomplete or inconsistent page")
            context.add(features, batch, ids, request.max_features, oid=oid)
            for feature in batch:
                current_oid = feature["properties"][oid]
                if last_oid is not None and current_oid <= last_oid:
                    raise SourceError("ArcGIS query object IDs are not strictly ordered")
                last_oid = current_oid
            if len(features) == count:
                if transfer:
                    raise SourceError("ArcGIS query still reports an exceeded transfer limit")
                return features, page_number
            if len(features) > count or not pagination or not transfer:
                raise SourceError("ArcGIS query feature count differs from its count response")
        raise SourceError("complete source query exceeds its pagination limit", 413)
