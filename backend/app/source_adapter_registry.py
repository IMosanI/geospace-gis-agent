"""Explicit server-owned adapter registry and bounded operation context."""
from dataclasses import dataclass
import re
import inspect
from .source_support import SourceError

@dataclass(frozen=True)
class SourceAdapterContext:
    http: object
    budget: object
    add: object
    checked_url: object

class SourceAdapterRegistry:
    def __init__(self, adapters):
        pending = {}
        for adapter in adapters:
            kind = getattr(adapter, "kind", None)
            if not isinstance(kind, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", kind):
                raise ValueError("invalid source adapter kind")
            if kind in pending:
                raise ValueError("duplicate source adapter kind")
            if any(not isinstance(getattr(adapter, field, None), str) or not 1 <= len(getattr(adapter, field)) <= 2000 for field in ("name", "description", "version")):
                raise ValueError("invalid source adapter descriptor")
            if any(not callable(getattr(adapter, method, None)) for method in ("discover", "fetch")):
                raise ValueError("invalid source adapter contract")
            try:
                inspect.signature(adapter.discover).bind(None, None)
                inspect.signature(adapter.fetch).bind(None, None, None)
            except (TypeError, ValueError):
                raise ValueError("invalid source adapter method signature") from None
            pending[kind] = adapter
        self._adapters = pending

    def get(self, kind):
        if kind not in self._adapters:
            raise SourceError("unsupported source adapter kind", 422)
        return self._adapters[kind]

    def descriptors(self):
        return [{field: getattr(adapter, field) for field in ("kind", "name", "description", "version")} for adapter in self._adapters.values()]

def default_registry():
    from .source_adapter_ogc import OgcAdapter
    from .source_adapter_arcgis import ArcgisAdapter
    from .source_adapter_geojson import GeojsonAdapter
    return SourceAdapterRegistry([OgcAdapter(), ArcgisAdapter(), GeojsonAdapter()])
