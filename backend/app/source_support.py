"""Shared protocol helpers; no transport or adapter imports."""
import re
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit, parse_qsl
from .json_values import finite_web_number
PAGE_SIZE = 1000

class SourceError(Exception):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


def _url(root, suffix, params=None):
    return root + suffix + ("?" + urlencode(sorted(params.items())) if params else "")


def _count(value, field):
    if type(value) is not int or value < 0 or value > 9007199254740991:
        raise SourceError("source service returned an invalid " + field)
    return value


def _bbox(value):
    if not isinstance(value, (tuple, list)) or len(value) != 4 or not all(finite_web_number(x) for x in value):
        return None
    w, s, e, n = value
    return tuple(value) if -180 <= w <= e <= 180 and -90 <= s <= n <= 90 else None


def _text(value, fallback="", limit=500):
    return (value if isinstance(value, str) else fallback)[:limit]


def _ogc_bbox(item):
    spatial = item.get("extent", {}).get("spatial", {}) if isinstance(item.get("extent"), dict) else {}
    if not isinstance(spatial, dict) or spatial.get("crs", "http://www.opengis.net/def/crs/OGC/1.3/CRS84") != "http://www.opengis.net/def/crs/OGC/1.3/CRS84":
        return None
    boxes = spatial.get("bbox")
    return _bbox(boxes[0]) if isinstance(boxes, list) and len(boxes) == 1 else None


def _arc_bbox(item):
    extent = item.get("extent")
    if not isinstance(extent, dict) or not isinstance(extent.get("spatialReference"), dict):
        return None
    sr = extent["spatialReference"]
    if sr.get("latestWkid", sr.get("wkid")) != 4326:
        return None
    return _bbox([extent.get(key) for key in ("xmin", "ymin", "xmax", "ymax")])


def _next(page, current, expected_path, query, checked_url):
    links = page.get("links", [])
    if not isinstance(links, list) or any(not isinstance(link, dict) for link in links):
        raise SourceError("source service returned invalid links")
    links = [link for link in links if link.get("rel") == "next"]
    if len(links) > 1:
        raise SourceError("source service returned multiple next pages")
    if not links:
        return None
    href = links[0].get("href")
    if not isinstance(href, str) or not href or any(ord(c) <= 32 or ord(c) == 127 for c in href):
        raise SourceError("source service returned an invalid next page")
    target = urljoin(current, href)
    parts = checked_url(target)
    initial = urlsplit(current)
    if parts.hostname != initial.hostname or parts.port not in (None, 443) or parts.path != expected_path:
        raise SourceError("source next page must keep the same origin and items path")
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    controlled = {"f", "bbox", "limit", "offset", "startIndex", "startindex", "page", "cursor"}
    if any(key not in controlled for key, _ in pairs) or len({key for key, _ in pairs}) != len(pairs):
        raise SourceError("source next page contains unsupported query parameters")
    params = dict(pairs)
    expected_f = str(query.get("f", "json"))
    if "f" in params and params["f"] != expected_f:
        raise SourceError("source next page changed the response format")
    params["f"] = expected_f
    expected_bbox = query.get("bbox")
    if "bbox" in params:
        if expected_bbox is None:
            raise SourceError("source next page changed the original bbox")
        try:
            supplied_bbox = [float(value) for value in params["bbox"].split(",")]
            original_bbox = [float(value) for value in str(expected_bbox).split(",")]
            if len(supplied_bbox) != 4 or not all(finite_web_number(value) for value in supplied_bbox) or supplied_bbox != original_bbox:
                raise ValueError()
        except (ValueError, TypeError):
            raise SourceError("source next page changed the original bbox") from None
    if expected_bbox is not None:
        params["bbox"] = str(expected_bbox)
    for key in ("offset", "startIndex", "startindex", "page", "limit"):
        if key in params:
            if not re.fullmatch(r"[0-9]{1,16}", params[key]):
                raise SourceError("source next page has an invalid pagination value")
            value = int(params[key])
            if value > 9007199254740991 or (key == "limit" and not 1 <= value <= int(query.get("limit", PAGE_SIZE))):
                raise SourceError("source next page has an invalid pagination value")
            params[key] = str(value)
    if "cursor" in params and (not params["cursor"] or len(params["cursor"]) > 2048 or any(ord(c) <= 32 or ord(c) == 127 for c in params["cursor"])):
        raise SourceError("source next page has an invalid cursor")
    if "limit" in query and "limit" not in params:
        params["limit"] = str(query["limit"])
    return urlunsplit(("https", parts.hostname, parts.path, urlencode(sorted(params.items())), ""))
