"""A complete static GeoJSON document, validated before local exact filtering."""
from shapely.geometry import box, shape
from .data import describe_collection
from .schemas import SourceCollection
from .source_support import SourceError, _count

class GeojsonAdapter:
    kind = "geojson"
    name = "Remote GeoJSON"
    description = "Complete anonymous HTTPS GeoJSON document with exact local bbox filtering."
    version = "1.0.0"

    def _document(self, context, endpoint):
        document = context.http.get_json(endpoint, context.budget, allowed_mime=("application/json", "application/geo+json", "text/plain"))
        links = document.get("links", [])
        if not isinstance(links, list) or any(not isinstance(link, dict) for link in links) or any(link.get("rel") == "next" for link in links):
            raise SourceError("static GeoJSON must be a complete document without next pages")
        features = document.get("features")
        if not isinstance(features, list):
            raise SourceError("static GeoJSON requires a features array")
        if len(features) > 10_000:
            raise SourceError("static GeoJSON exceeds its feature limit", 413)
        for field in ("numberMatched", "numberReturned"):
            if field in document and _count(document[field], field) != len(features):
                raise SourceError("static GeoJSON count differs from its features")
        props = document.get("properties", {})
        if props is not None and not isinstance(props, dict):
            raise SourceError("static GeoJSON has invalid collection properties")
        for marker in (document, props or {}):
            if "exceededTransferLimit" in marker and marker["exceededTransferLimit"] is not False:
                raise SourceError("static GeoJSON reports a partial transfer")
        guarded = []
        context.add(guarded, features, set(), 10_000)
        try:
            descriptor = describe_collection("Remote document", document)
        except ValueError as error:
            raise SourceError("static GeoJSON failed WGS84 validation", 413 if "exceeds" in str(error) else 502) from None
        context.budget.check()
        return features, descriptor

    def discover(self, context, root):
        _, descriptor = self._document(context, root)
        return [SourceCollection(id="data", title="GeoJSON document", bbox=descriptor.bbox)], False

    def fetch(self, context, source, request):
        if request.collection_id != "data":
            raise SourceError("invalid GeoJSON collection ID", 422)
        features, _ = self._document(context, source.endpoint)
        if request.bbox is not None:
            bounds = box(*request.bbox)
            features = [feature for feature in features if shape(feature["geometry"]).intersects(bounds)]
        if len(features) > request.max_features:
            raise SourceError("complete source query exceeds max_features", 413)
        return features, 1
