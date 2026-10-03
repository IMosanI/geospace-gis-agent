"""Controlled protocol adapter."""
import re
from urllib.parse import quote, urlsplit
from .data import check_crs
from .schemas import SourceCollection
from .source_support import SourceError, _url, _count, _text, _ogc_bbox, _arc_bbox, _next
from .source_support import PAGE_SIZE
MAX_PAGES = 10

class OgcAdapter:
    kind = "ogc_features"
    name = "OGC API Features"
    description = "Anonymous bounded WGS84 feature snapshots."
    version = "1.0.0"

    def discover(self, context, root):
        budget = context.budget
        body = context.http.get_json(_url(root, "/collections", {"f": "json"}), budget)
        items = body.get("collections")
        if not isinstance(items, list):
            raise SourceError("source service returned invalid collections")
        candidates = []
        for item in items:
            if not isinstance(item, dict):
                raise SourceError("source service returned an invalid collection")
            if item.get("itemType", "feature") != "feature":
                continue
            identifier = item.get("id")
            if not isinstance(identifier, str) or not 1 <= len(identifier) <= 128:
                raise SourceError("source service returned an invalid collection ID")
            candidates.append(SourceCollection(id=identifier, title=_text(item.get("title"), identifier),
                                               description=_text(item.get("description"), limit=2000) or None,
                                               bbox=_ogc_bbox(item)))
        truncated = len(candidates) > 100 or _next(body, _url(root, "/collections"), urlsplit(root).path + "/collections", {"f": "json"}, context.checked_url) is not None
        return candidates, truncated

    def fetch(self, context, source, request):
        budget = context.budget
        path = "/collections/" + quote(request.collection_id, safe="") + "/items"
        params = {"f": "json", "limit": min(PAGE_SIZE, request.max_features)}
        if request.bbox is not None:
            params["bbox"] = ",".join(str(x) for x in request.bbox)
        url = _url(source.endpoint, path, params)
        expected_path = urlsplit(url).path
        features, ids, seen, matched = [], set(), set(), None
        for page_number in range(1, MAX_PAGES + 1):
            if url in seen:
                raise SourceError("source pagination cycle detected")
            seen.add(url)
            page = context.http.get_json(url, budget)
            if page.get("type") != "FeatureCollection":
                raise SourceError("source service must return a FeatureCollection")
            try:
                check_crs(page)
            except ValueError:
                raise SourceError("source service returned a non-WGS84 CRS") from None
            batch = page.get("features")
            if not isinstance(batch, list):
                raise SourceError("source service returned an invalid features array")
            if "numberReturned" in page and _count(page["numberReturned"], "numberReturned") != len(batch):
                raise SourceError("source numberReturned differs from its features")
            if "numberMatched" in page:
                count = _count(page["numberMatched"], "numberMatched")
                if matched is not None and matched != count:
                    raise SourceError("source matched count changed during pagination")
                matched = count
                if matched > request.max_features:
                    raise SourceError("complete source query exceeds max_features", 413)
            context.add(features, batch, ids, request.max_features)
            next_url = _next(page, url, expected_path, params, context.checked_url)
            if next_url is None:
                if matched is not None and matched != len(features):
                    raise SourceError("source final feature count differs from numberMatched")
                return features, page_number
            if not batch:
                raise SourceError("source pagination did not make progress")
            if len(features) >= request.max_features or page_number == MAX_PAGES:
                raise SourceError("complete source query exceeds its pagination limit", 413)
            url = next_url
        raise SourceError("source pagination limit exceeded", 413)
