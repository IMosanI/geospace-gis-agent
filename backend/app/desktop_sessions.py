"""Transient metadata from a human-enabled desktop bridge. Never project data.

A registry belongs to one running WorkspaceStore (one managed service). It is not
serialized into projects, project packages or a database. Session identifiers
are correlation keys for the existing local/single-user trust boundary, not
credentials or a multi-user authorization scheme.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import Lock
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, StringConstraints, field_validator, model_validator

from .registry import ToolError
from .schemas import StrictModel

MAX_BODY = 16 * 1024
TTL_SECONDS = 90
CLOSE_GRACE_SECONDS = 180
MAX_LIVE = 64
MAX_LIVE_PER_PROJECT = 8
MAX_SLOTS = 256                   # live + tombstones, never evict a fresh tombstone
MAX_SLOTS_PER_PROJECT = 32
MAX_SEQUENCE = 2**53 - 1         # exact across Python, JS and desktop clients


def display_label(value: str) -> str:
    # These are display labels, NOT provider URIs, WKT, expressions or paths.
    # A client should omit a field it cannot safely describe. Do not echo a
    # rejected label: a provider string may contain credentials.
    if not value.strip() or any(not (ch.isalnum() or ch in " _-.()（）[]+·–—") for ch in value):
        raise ValueError("expected a short display label, not a path, URI or expression")
    if value.lstrip().lower().startswith(("bearer ", "basic ")):
        raise ValueError("credentials are not desktop metadata")
    return value


Label = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=120), AfterValidator(display_label)]
ShortLabel = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=64), AfterValidator(display_label)]
OpaqueId = Annotated[str, StringConstraints(strict=True, max_length=128, pattern=r"^[A-Za-z0-9_.-]+$")]
ResourceVersion = Annotated[str, StringConstraints(strict=True, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")]
AuthorityCRS = Annotated[str, StringConstraints(strict=True, pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,15}:[A-Za-z0-9_.-]{1,24}$")]
Capability = Annotated[str, StringConstraints(strict=True, pattern=r"^[a-zA-Z][a-zA-Z0-9_.-]{0,47}$")]
Count = Annotated[int, Field(strict=True, ge=0, le=MAX_SEQUENCE)]
Coordinate = Annotated[float, Field(strict=True, allow_inf_nan=False)]
Sequence = Annotated[int, Field(strict=True, ge=1, le=MAX_SEQUENCE)]


class DesktopField(StrictModel):
    name: Label
    type: ShortLabel


class DesktopLayer(StrictModel):
    id: OpaqueId
    name: Label
    kind: Literal["vector", "raster", "other"]
    crs: AuthorityCRS | None = None
    feature_count: Count | None = None
    selected_count: Count | None = None
    fields: list[DesktopField] = Field(default_factory=list, max_length=32)
    geospace_layer_id: OpaqueId | None = None
    geospace_resource_version: ResourceVersion | None = None

    @model_validator(mode="after")
    def consistent(self):
        if (self.geospace_layer_id is None) != (self.geospace_resource_version is None):
            raise ValueError("snapshot layer and resource version must be supplied together")
        if self.feature_count is not None and self.selected_count is not None and self.selected_count > self.feature_count:
            raise ValueError("selected count exceeds feature count")
        return self


class DesktopView(StrictModel):
    crs: AuthorityCRS
    extent: tuple[Coordinate, Coordinate, Coordinate, Coordinate]

    @field_validator("extent")
    @classmethod
    def positive_extent(cls, extent):
        xmin, ymin, xmax, ymax = extent
        if xmin >= xmax or ymin >= ymax:
            raise ValueError("extent must be ordered with positive width and height")
        return extent


class DesktopUpdate(StrictModel):
    host: Literal["qgis", "arcgis-pro"]
    host_version: ShortLabel
    sequence: Sequence
    active_layer: DesktopLayer | None = None
    view: DesktopView | None = None
    capabilities: list[Capability] = Field(default_factory=list, max_length=16)


@dataclass
class _Slot:
    # A tombstone retains no desktop metadata. Its deadline is monotonic.
    expires: float
    snapshot: DesktopUpdate | None = None
    updated_at: str | None = None


class DesktopSessions:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = Lock()
        self._slots: dict[tuple[str, str], _Slot] = {}

    def _prune(self, now):
        for key, slot in list(self._slots.items()):
            if slot.expires <= now and slot.snapshot is not None:
                self._slots[key] = slot = _Slot(slot.expires + CLOSE_GRACE_SECONDS)
            if slot.expires <= now:
                del self._slots[key]

    def _can_reserve(self, project_id, *, live):
        local = [slot for (pid, _), slot in self._slots.items() if pid == project_id]
        if len(self._slots) >= MAX_SLOTS or len(local) >= MAX_SLOTS_PER_PROJECT:
            raise ToolError("desktop session capacity reached; retry later", 429)
        if live and (sum(s.snapshot is not None for s in self._slots.values()) >= MAX_LIVE or
                     sum(s.snapshot is not None for s in local) >= MAX_LIVE_PER_PROJECT):
            raise ToolError("too many live desktop sessions", 429)

    @staticmethod
    def _describe(sid, slot, versions):
        snapshot = slot.snapshot
        assert snapshot is not None
        active = snapshot.active_layer
        state = "unbound"
        if active and active.geospace_layer_id is not None:
            state = ("matched" if versions.get(active.geospace_layer_id) == active.geospace_resource_version
                     else "stale")
        # "matched" compares a previously sent snapshot's version only. It
        # never asserts that edits/selection on the native desktop were sent.
        return {**snapshot.model_dump(mode="json"), "session_id": sid, "binding_state": state,
                "updated_at": slot.updated_at}

    def put(self, project, sid, update):
        with self._lock:
            now = self._clock()
            self._prune(now)
            key = project.id, sid
            slot = self._slots.get(key)
            if slot is None:
                self._can_reserve(project.id, live=True)
            else:
                last = slot.snapshot
                if last is None:
                    raise ToolError("desktop session expired or closed; open a new session", 409)
                if last.host != update.host:
                    raise ToolError("desktop session host mismatch", 409)
                if update.sequence < last.sequence or (update.sequence == last.sequence and update != last):
                    raise ToolError("desktop update sequence is stale or conflicting", 409)
                if update.sequence == last.sequence:
                    # Safe retry; unlike a new heartbeat it cannot extend TTL.
                    return self._describe(sid, slot, {layer.id:layer.resource.version for layer in project.layers})
            slot = _Slot(now + TTL_SECONDS, update, datetime.now(timezone.utc).isoformat())
            self._slots[key] = slot
            return self._describe(sid, slot, {layer.id:layer.resource.version for layer in project.layers})

    def close(self, project_id, sid):
        with self._lock:
            now = self._clock()
            self._prune(now)
            key = project_id, sid
            slot = self._slots.get(key)
            if slot is None:  # close may precede an in-flight first update
                self._can_reserve(project_id, live=False)
            if slot is None or slot.snapshot is not None:
                self._slots[key] = _Slot(now + CLOSE_GRACE_SECONDS)
        return {"closed": True}

    def list(self, project):
        versions = {layer.id:layer.resource.version for layer in project.layers}
        with self._lock:
            self._prune(self._clock())
            return [self._describe(sid, slot, versions) for (pid, sid), slot in sorted(self._slots.items())
                    if pid == project.id and slot.snapshot is not None]
