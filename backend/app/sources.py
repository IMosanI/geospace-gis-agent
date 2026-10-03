"""Bounded anonymous vector snapshots. DNS is checked and pinned for each HTTPS request."""

from __future__ import annotations

import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import time
import threading
import queue
from contextlib import contextmanager
from datetime import datetime, timezone
from urllib.parse import quote, unquote, urlencode, urljoin, urlsplit, urlunsplit, parse_qsl
from uuid import uuid4

from .data import MAX_DATASET_BYTES, WGS84_NAMES, check_crs, describe_collection
from .json_values import finite_web_number
from .schemas import SourceCollection, SourceCreate, SourceImport, SourceProvenance, SourceRecord

DEFAULT_HOSTS = {"demo.pygeoapi.io", "sampleserver6.arcgisonline.com"}
MAX_PAGES = 10
PAGE_SIZE = 1000
DISCOVERY_BYTES = 1024 * 1024
DEADLINE_SECONDS = 60
REQUEST_SECONDS = 10


class SourceError(Exception):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


def allowed_hosts():
    configured = os.environ.get("GEOSPACE_SOURCE_HOSTS")
    return {host.strip().lower() for host in configured.split(",") if host.strip()} if configured is not None else DEFAULT_HOSTS


def checked_url(url: str, *, endpoint=False, hosts=None):
    """Validate before network access; endpoint accepts no user-supplied query."""
    try:
        if not isinstance(url, str) or len(url) > 4096 or any(ord(c) <= 32 or ord(c) == 127 for c in url):
            raise ValueError()
        parts = urlsplit(url)
        host = parts.hostname
        if parts.scheme != "https" or not host or parts.port not in (None, 443):
            raise ValueError()
        if parts.username is not None or parts.password is not None or parts.fragment or (endpoint and parts.query):
            raise ValueError()
        if "\\" in url or "%" in parts.netloc or host.endswith(".") or host not in (allowed_hosts() if hosts is None else hosts):
            raise ValueError()
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise ValueError()
        # Encoded controls/backslashes and traversal can alter proxy/server paths.
        decoded = unquote(parts.path)
        if any(ord(c) <= 32 or ord(c) == 127 for c in decoded) or "\\" in decoded or any(segment in (".", "..") for segment in decoded.split("/")):
            raise ValueError()
        return parts
    except (ValueError, TypeError):
        raise SourceError("source URL must use an allowed public HTTPS host and safe path", 422 if endpoint else 502) from None


def endpoint_url(url):
    parts = checked_url(url, endpoint=True)
    return urlunsplit(("https", parts.hostname, parts.path.rstrip("/"), "", ""))


def _public_address(address):
    value = ipaddress.ip_address(address)
    return value.is_global and not (value.is_multicast or value.is_reserved or value.is_unspecified)


def _doh_resolve(host):
    # Explicit deployment choice for networks whose system DNS uses fake IPs.
    # The fixed resolver uses normal TLS validation; no user-controlled URL.
    import httpx
    deadline = time.monotonic() + REQUEST_SECONDS
    addresses = []
    try:
        with httpx.Client(trust_env=False, follow_redirects=False) as client:
            for kind, code in (("A", 1), ("AAAA", 28)):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise SourceError("source DNS resolution exceeded its time limit")
                with client.stream("GET", "https://dns.google/resolve",
                                   params={"name": host, "type": kind, "edns_client_subnet": "0.0.0.0/0", "cd": "false"},
                                   headers={"Accept": "application/dns-json"}, timeout=remaining) as response:
                    if response.status_code != 200 or response.headers.get("content-type", "").split(";")[0] not in ("application/json", "application/dns-json"):
                        raise SourceError("source DNS resolver returned an invalid response")
                    data = bytearray()
                    for chunk in response.iter_bytes():
                        if time.monotonic() >= deadline or len(data) + len(chunk) > 65536:
                            raise SourceError("source DNS response exceeded its resource limit")
                        data.extend(chunk)
                value = json.loads(data)
                if not isinstance(value, dict) or type(value.get("Status")) is not int or value["Status"] != 0 or value.get("TC") is not False:
                    raise SourceError("source DNS resolver returned an invalid response")
                answers = value.get("Answer", [])
                if not isinstance(answers, list):
                    raise SourceError("source DNS resolver returned an invalid answer")
                for answer in answers:
                    if not isinstance(answer, dict) or type(answer.get("type")) is not int:
                        raise SourceError("source DNS resolver returned an invalid answer")
                    if answer["type"] in (1, 28):
                        address = ipaddress.ip_address(answer.get("data"))
                        if address.version != (4 if answer["type"] == 1 else 6) or not _public_address(address):
                            raise SourceError("source host must resolve only to public addresses")
                        addresses.append(str(address))
    except SourceError:
        raise
    except (ValueError, TypeError, OSError, httpx.HTTPError):
        raise SourceError("source DNS resolution failed") from None
    return list(dict.fromkeys(addresses))


def _check_content_crs(value):
    if value is None:
        return
    if not isinstance(value, str) or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise SourceError("source service returned an invalid Content-Crs header")
    value = value.strip()
    if value.startswith("<") and value.endswith(">"):
        value = value[1:-1]
    allowed = WGS84_NAMES | {
        "http://www.opengis.net/def/crs/OGC/1.3/CRS84",
        "https://www.opengis.net/def/crs/OGC/1.3/CRS84",
        "http://www.opengis.net/def/crs/EPSG/0/4326",
        "https://www.opengis.net/def/crs/EPSG/0/4326",
    }
    if value not in allowed:
        # Reject ambiguous/multiple header values as well as projected CRS.
        raise SourceError("source service returned a non-WGS84 Content-Crs header")


def _resolve(host, timeout=None):
    mode = os.environ.get("GEOSPACE_SOURCE_DNS", "system")
    if mode not in ("system", "google_doh"):
        raise SourceError("source DNS configuration is invalid")
    result = queue.Queue(maxsize=1)

    def resolve():
        try:
            if mode == "google_doh":
                addresses = _doh_resolve(host)
            else:
                addresses = [item[4][0] for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
            result.put(addresses)
        except (OSError, SourceError) as error:
            result.put(error)

    # libc DNS lookup has no Python socket timeout. The bound also covers
    # a stalled fixed DoH resolver without occupying the request worker.
    threading.Thread(target=resolve, daemon=True).start()
    try:
        addresses = result.get(timeout=min(REQUEST_SECONDS, timeout) if timeout is not None else REQUEST_SECONDS)
    except queue.Empty:
        raise SourceError("source DNS resolution exceeded its time limit") from None
    if isinstance(addresses, SourceError):
        raise addresses
    if isinstance(addresses, OSError):
        raise SourceError("source DNS resolution failed") from None
    return addresses


class _PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, addresses, timeout):
        super().__init__(host, port=443, timeout=timeout, context=ssl.create_default_context())
        self.addresses = addresses
        self.deadline = time.monotonic() + timeout

    def connect(self):
        # Use the validated address directly, preserving certificate/SNI hostname.
        # No proxy env, second DNS lookup, redirect or credential propagation.
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError()
        self.sock = socket.create_connection((self.addresses[0], 443), min(self.timeout, remaining))
        try:
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError()
            # TLS handshake uses one overall timeout, including the interval
            # before the watchdog can observe the wrapped SSL socket.
            self.sock.settimeout(min(self.timeout, remaining))
            self.sock = self._context.wrap_socket(self.sock, server_hostname=self.host)
            if time.monotonic() >= self.deadline:
                raise TimeoutError()
        except BaseException:
            self.sock.close()
            raise


@contextmanager
def _open(url, addresses, timeout):
    parts = urlsplit(url)
    connection = _PinnedHTTPS(parts.hostname, addresses, timeout)
    state = {"socket": None}
    response = None

    def abort():
        # Socket timeouts alone restart on every recv. An absolute watchdog
        # covers slow headers, chunk framing and body bytes across all reads.
        sock = state["socket"] or connection.sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    timer = threading.Timer(timeout, abort)
    timer.daemon = True
    timer.start()
    try:
        connection.request("GET", parts.path + ("?" + parts.query if parts.query else ""),
                           headers={"Accept": "application/geo+json, application/json", "Accept-Encoding": "identity"})
        # HTTP/1.0/Connection:close getresponse may clear connection.sock while
        # its buffered response still owns the socket. Keep it for shutdown.
        state["socket"] = connection.sock
        response = connection.getresponse()
        yield response
    finally:
        timer.cancel()
        if response is not None:
            response.close()
        connection.close()


class SafeHTTP:
    """Inject resolver/opener/clock for deterministic tests, without live DNS or HTTP."""
    def __init__(self, *, resolver=None, opener=None, clock=None, hosts=None):
        self.resolver = resolver or _resolve
        self.default_resolver = resolver is None
        self.opener = opener or _open
        self.clock = clock or time.monotonic
        self.hosts = hosts

    def get_json(self, url, budget):
        parts = checked_url(url, hosts=self.hosts)
        budget.check()
        try:
            # Late pages must give DNS only the operation's remaining time.
            # Injected deterministic resolvers retain the one-argument API.
            addresses = (self.resolver(parts.hostname, timeout=min(REQUEST_SECONDS, budget.remaining()))
                         if self.default_resolver else self.resolver(parts.hostname))
            if not addresses or any(not _public_address(address) for address in addresses):
                raise SourceError("source host must resolve only to public addresses")
            budget.check()
            timeout = min(REQUEST_SECONDS, budget.remaining())
            with self.opener(url, addresses, timeout) as response:
                budget.check()
                if response.status != 200:
                    raise SourceError("source service returned an unsuccessful HTTP response")
                _check_content_crs(response.getheader("Content-Crs"))
                media = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
                if media not in ("application/json", "application/geo+json"):
                    raise SourceError("source service must return JSON or GeoJSON")
                if response.getheader("Content-Encoding", "identity").lower() not in ("", "identity"):
                    raise SourceError("compressed upstream responses are not supported")
                length = response.getheader("Content-Length")
                if length is not None:
                    try:
                        size = int(length)
                    except (TypeError, ValueError):
                        raise SourceError("source service returned an invalid response length") from None
                    if size < 0:
                        raise SourceError("source service returned an invalid response length")
                    if size > budget.bytes_left:
                        raise SourceError("source response exceeds the byte limit", 413)
                chunks = bytearray()
                while True:
                    budget.check()
                    # Tighten the socket timeout so reads cannot exceed total deadline.
                    sock = getattr(getattr(response, "fp", None), "raw", None)
                    sock = getattr(sock, "_sock", None)
                    if sock is not None:
                        sock.settimeout(min(REQUEST_SECONDS, budget.remaining()))
                    # HTTPResponse.read(n) can make repeated internal recv calls
                    # without returning during a slow drip. read1 returns after
                    # one underlying read so the absolute deadline is checked.
                    # The read fallback is only for injected test responses.
                    read_chunk = getattr(response, "read1", response.read)
                    chunk = read_chunk(min(65536, budget.bytes_left + 1))
                    budget.check()
                    if not chunk:
                        break
                    budget.bytes_left -= len(chunk)
                    if budget.bytes_left < 0:
                        raise SourceError("source response exceeds the byte limit", 413)
                    chunks.extend(chunk)
                if length is not None and len(chunks) != size:
                    raise SourceError("source service returned an incomplete response")
            value = json.loads(chunks, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
            if not isinstance(value, dict) or "error" in value:
                raise SourceError("source service returned an invalid JSON object")
            return value
        except SourceError:
            budget.check()
            raise
        except (OSError, ValueError, UnicodeDecodeError, http.client.HTTPException):
            budget.check()
            raise SourceError("source service could not provide a valid response") from None


class Budget:
    def __init__(self, http, byte_limit):
        self.http = http
        self.end = http.clock() + DEADLINE_SECONDS
        self.bytes_left = byte_limit

    def remaining(self):
        return self.end - self.http.clock()

    def check(self):
        if self.remaining() <= 0:
            raise SourceError("source fetch exceeded its time limit", 413)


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


def _next(page, current, expected_path, query):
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


class OnlineSources:
    def __init__(self, http=None):
        self.http = http or SafeHTTP()

    def discover(self, request: SourceCreate):
        root = endpoint_url(request.endpoint)
        budget = Budget(self.http, DISCOVERY_BYTES)
        if request.kind == "ogc_features":
            body = self.http.get_json(_url(root, "/collections", {"f": "json"}), budget)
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
            truncated = len(candidates) > 100 or _next(body, _url(root, "/collections"), urlsplit(root).path + "/collections", {"f": "json"}) is not None
        else:
            if not root.endswith("/FeatureServer"):
                raise SourceError("ArcGIS endpoint must be a FeatureServer root", 422)
            body = self.http.get_json(_url(root, "", {"f": "json"}), budget)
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
        ids = [item.id for item in candidates]
        if len(ids) != len(set(ids)):
            raise SourceError("source service returned duplicate collection IDs")
        budget.check()
        return SourceRecord(id=str(uuid4()), name=request.name, kind=request.kind, endpoint=root,
                            created_at=datetime.now(timezone.utc), collections=candidates[:100], collections_truncated=truncated)

    def fetch(self, source: SourceRecord, request: SourceImport):
        if request.collection_id not in {item.id for item in source.collections}:
            raise SourceError("collection does not belong to this source", 422)
        # Re-validate persisted connections against current policy before every fetch.
        endpoint_url(source.endpoint)
        budget = Budget(self.http, min(MAX_DATASET_BYTES, 5 * 1024 * 1024))
        if source.kind == "ogc_features":
            features, pages = self._ogc(source, request, budget)
        else:
            features, pages = self._arcgis(source, request, budget)
        collection = {"type": "FeatureCollection", "features": features}
        try:
            descriptor = describe_collection(request.name, collection)
        except ValueError as error:
            if "exceeds" in str(error):
                raise SourceError("source dataset exceeds the resource limit", 413) from None
            raise SourceError("source features failed WGS84 GeoJSON validation") from None
        budget.check()
        descriptor.source = SourceProvenance(source_id=source.id, kind=source.kind, endpoint=source.endpoint,
                                             collection_id=request.collection_id, query_bbox=request.bbox,
                                             fetched_at=datetime.now(timezone.utc), feature_count=len(features),
                                             page_count=pages, complete=True)
        return descriptor, collection

    def _add(self, features, batch, ids, limit, oid=None):
        if not isinstance(batch, list):
            raise SourceError("source service returned an invalid features array")
        for feature in batch:
            if not isinstance(feature, dict):
                raise SourceError("source service returned an invalid feature")
            if "id" in feature:
                identifier = feature["id"]
                if isinstance(identifier, bool) or not isinstance(identifier, (str, int, float)) or (isinstance(identifier, (int, float)) and not finite_web_number(identifier)):
                    raise SourceError("source feature has an invalid ID")
                key = ("string" if isinstance(identifier, str) else "number", identifier)
                if key in ids:
                    raise SourceError("source service returned duplicate feature IDs")
                ids.add(key)
            if oid:
                props = feature.get("properties")
                if not isinstance(props, dict) or oid not in props or type(props[oid]) is not int or not finite_web_number(props[oid]):
                    raise SourceError("source feature has an invalid object ID")
                key = ("objectid", props[oid])
                if key in ids:
                    raise SourceError("source service returned duplicate object IDs")
                ids.add(key)
            features.append(feature)
            if len(features) > limit:
                raise SourceError("complete source query exceeds max_features", 413)

    def _ogc(self, source, request, budget):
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
            page = self.http.get_json(url, budget)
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
            self._add(features, batch, ids, request.max_features)
            next_url = _next(page, url, expected_path, params)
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

    def _arcgis(self, source, request, budget):
        if not re.fullmatch(r"0|[1-9][0-9]*", request.collection_id):
            raise SourceError("invalid ArcGIS layer ID", 422)
        layer = source.endpoint + "/" + request.collection_id
        metadata = self.http.get_json(_url(layer, "", {"f": "json"}), budget)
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
        count_body = self.http.get_json(_url(layer, "/query", {**params, "f": "json", "returnCountOnly": "true"}), budget)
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
            page = self.http.get_json(_url(layer, "/query", query), budget)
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
            self._add(features, batch, ids, request.max_features, oid=oid)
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


def get_online_sources():
    return OnlineSources()
