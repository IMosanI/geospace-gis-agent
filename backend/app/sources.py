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
import zlib
import threading
import queue
from contextlib import contextmanager
from datetime import datetime, timezone
from urllib.parse import unquote, urlsplit, urlunsplit
from uuid import uuid4

from .source_adapter_registry import SourceAdapterContext, default_registry
from .data import MAX_DATASET_BYTES, WGS84_NAMES, check_crs, describe_collection
from .json_values import finite_web_number
from .schemas import SourceCreate, SourceImport, SourceProvenance, SourceRecord

DEFAULT_HOSTS = {"ows.terrestris.de", "ahocevar.com", "demo.pygeoapi.io", "sampleserver6.arcgisonline.com", "raw.githubusercontent.com", "earth-search.aws.element84.com", "sentinel-cogs.s3.us-west-2.amazonaws.com"}
MAX_PAGES = 10
DISCOVERY_BYTES = 1024 * 1024
DEADLINE_SECONDS = 60
REQUEST_SECONDS = 10


from .source_support import SourceError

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
def _open(url, addresses, timeout, headers=None):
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
                           headers={"Accept": "application/geo+json, application/json, image/tiff, application/octet-stream", "Accept-Encoding": "identity", **(headers or {})})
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


def _json_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate JSON object member")
        value[key] = item
    return value


class SafeHTTP:
    """Inject resolver/opener/clock for deterministic tests, without live DNS or HTTP."""
    def __init__(self, *, resolver=None, opener=None, clock=None, hosts=None, range_opener=None,
                 json_timeout=None, json_gzip=False):
        self.resolver = resolver or _resolve
        self.default_resolver = resolver is None
        self.opener = opener or _open
        self.clock = clock or time.monotonic
        self.hosts = hosts
        self.range_opener = range_opener or _open
        self.json_timeout = json_timeout
        self.json_gzip = json_gzip

    def get_json(self, url, budget, *, allowed_mime=("application/json", "application/geo+json")):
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
            timeout = min(self.json_timeout or REQUEST_SECONDS, budget.remaining())
            with self.opener(url, addresses, timeout) as response:
                budget.check()
                if response.status != 200:
                    raise SourceError("source service returned an unsuccessful HTTP response")
                _check_content_crs(response.getheader("Content-Crs"))
                media = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
                if media not in allowed_mime:
                    raise SourceError("source service must return JSON or GeoJSON")
                encoding = response.getheader("Content-Encoding", "identity").lower()
                if encoding not in ("", "identity") and not (self.json_gzip and encoding == "gzip"):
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
                        sock.settimeout(min(timeout, budget.remaining()))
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
            if encoding == "gzip":
                # Charge the larger of the wire size and decoded size. Never allocate
                # beyond the remaining budget, even for a misleading gzip trailer.
                limit = budget.bytes_left + len(chunks)
                decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
                try:
                    decoded = decoder.decompress(chunks, limit + 1)
                except zlib.error:
                    raise SourceError("invalid gzip response") from None
                if len(decoded) > limit:
                    raise SourceError("source response exceeds the byte limit", 413)
                if not decoder.eof or decoder.unused_data:
                    raise SourceError("invalid gzip response")
                budget.bytes_left = min(budget.bytes_left, limit - len(decoded))
                budget.check()
                chunks = decoded
            value = json.loads(chunks, object_pairs_hook=_json_object, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
            if not isinstance(value, dict) or "error" in value:
                raise SourceError("source service returned an invalid JSON object")
            return value
        except SourceError:
            budget.check()
            raise
        except (OSError, ValueError, UnicodeDecodeError, http.client.HTTPException):
            budget.check()
            raise SourceError("source service could not provide a valid response") from None


    def get_binary(self, url, budget, *, byte_limit=64*1024*1024, allowed_mime=("image/tiff", "image/geotiff", "application/geotiff", "application/octet-stream", "binary/octet-stream")):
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
                media = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
                if media not in allowed_mime:
                    raise SourceError("source asset returned an unsupported content type")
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
                    if size > min(budget.bytes_left, byte_limit):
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
                    if len(chunks)+len(chunk)>byte_limit:
                        raise SourceError("source asset exceeds the byte limit", 413)
                    chunks.extend(chunk)
                if length is not None and len(chunks) != size:
                    raise SourceError("source service returned an incomplete response")
            return bytes(chunks)
        except SourceError:
            budget.check()
            raise
        except (OSError, ValueError, UnicodeDecodeError, http.client.HTTPException):
            budget.check()
            raise SourceError("source service could not provide a valid response") from None


    def get_range(self, url, budget, start, end, *, expected_etag=None):
        parts = checked_url(url, endpoint=True, hosts=self.hosts)
        budget.check()
        try:
            addresses = (self.resolver(parts.hostname, timeout=min(REQUEST_SECONDS,budget.remaining())) if self.default_resolver else self.resolver(parts.hostname))
            if not addresses or any(not _public_address(address) for address in addresses):
                raise SourceError("source host must resolve only to public addresses")
            with self.range_opener(url, addresses, min(REQUEST_SECONDS,budget.remaining()), {"Range":f"bytes={start}-{end}", **({"If-Match":expected_etag} if expected_etag else {})}) as response:
                if response.status == 412:
                    raise SourceError("COG asset changed during import",409)
                if response.status != 206:
                    raise SourceError("COG asset must support exact HTTP byte ranges",422)
                etag=response.getheader("ETag", "")
                if not re.fullmatch(r'"[!#-~]+"',etag):
                    raise SourceError("COG ranges require a strong ETag verifier",422)
                if expected_etag is not None and etag!=expected_etag:
                    raise SourceError("COG asset changed during import",409)
                if response.getheader("Content-Encoding","identity").lower() not in ("","identity"):
                    raise SourceError("compressed range responses are unsupported")
                media=response.getheader("Content-Type", "").split(";",1)[0].strip().lower()
                if media not in ("image/tiff","image/geotiff","application/geotiff","application/octet-stream","binary/octet-stream"):
                    raise SourceError("source asset must return TIFF or binary content")
                match=re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)",response.getheader("Content-Range", ""))
                if not match: raise SourceError("invalid COG Content-Range")
                actual_start,actual_end,total=map(int,match.groups())
                if actual_start!=start or actual_end!=min(end,total-1) or not 0<=start<=actual_end<total:
                    raise SourceError("COG server returned an unexpected byte range")
                amount=actual_end-start+1
                length=response.getheader("Content-Length")
                if length is not None and length!=str(amount): raise SourceError("invalid COG response length")
                if amount>budget.bytes_left: raise SourceError("source response exceeds the byte limit",413)
                result=bytearray()
                while True:
                    budget.check()
                    chunk=getattr(response,"read1",response.read)(min(65536,amount-len(result)+1))
                    if not chunk: break
                    budget.bytes_left-=len(chunk); result.extend(chunk)
                    if len(result)>amount or budget.bytes_left<0: raise SourceError("COG response exceeds byte range",413)
                if len(result)!=amount: raise SourceError("incomplete COG byte range")
                budget.check()
                return bytes(result),total,etag
        except SourceError: raise
        except (OSError,ValueError,http.client.HTTPException):
            raise SourceError("source service could not provide a valid byte range") from None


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


class OnlineSources:
    def __init__(self, http=None, registry=None):
        self.http = http or SafeHTTP()
        self.registry = registry if registry is not None else default_registry()

    def discover(self, request: SourceCreate):
        adapter = self.registry.get(request.kind)
        root = endpoint_url(request.endpoint)
        budget = Budget(self.http, DISCOVERY_BYTES)
        context = SourceAdapterContext(self.http, budget, self._add, checked_url)
        candidates, truncated = adapter.discover(context, root)
        if type(truncated) is not bool:
            raise SourceError("source adapter returned invalid collection truncation metadata")
        truncated = truncated or len(candidates) > 100
        ids = [item.id for item in candidates]
        if len(ids) != len(set(ids)):
            raise SourceError("source service returned duplicate collection IDs")
        budget.check()
        return SourceRecord(id=str(uuid4()), name=request.name, kind=request.kind, adapter_version=adapter.version, endpoint=root,
                            created_at=datetime.now(timezone.utc), collections=candidates[:100], collections_truncated=truncated)

    def fetch(self, source: SourceRecord, request: SourceImport):
        adapter = self.registry.get(source.kind)
        if request.collection_id not in {item.id for item in source.collections}:
            raise SourceError("collection does not belong to this source", 422)
        # Re-validate persisted connections against current policy before every fetch.
        endpoint_url(source.endpoint)
        budget = Budget(self.http, min(MAX_DATASET_BYTES, 5 * 1024 * 1024))
        context = SourceAdapterContext(self.http, budget, self._add, checked_url)
        features, pages = adapter.fetch(context, source, request)
        if type(pages) is not int or not 0 <= pages <= MAX_PAGES or (features and pages == 0):
            raise SourceError("source adapter returned invalid page count")
        guarded = []
        self._add(guarded, features, set(), min(request.max_features, 10_000))
        features = guarded
        collection = {"type": "FeatureCollection", "features": features}
        try:
            descriptor = describe_collection(request.name, collection)
        except ValueError as error:
            if "exceeds" in str(error):
                raise SourceError("source dataset exceeds the resource limit", 413) from None
            raise SourceError("source features failed WGS84 GeoJSON validation") from None
        if descriptor.byte_size > min(MAX_DATASET_BYTES, 5 * 1024 * 1024):
            raise SourceError("source dataset exceeds the resource limit", 413)
        budget.check()
        descriptor.source = SourceProvenance(source_id=source.id, kind=source.kind, adapter_version=adapter.version, endpoint=source.endpoint,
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


def get_online_sources():
    return OnlineSources()
