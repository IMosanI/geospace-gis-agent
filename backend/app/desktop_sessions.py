"""Transient metadata from a human-enabled desktop bridge. Never project data.

A registry belongs to one running WorkspaceStore (one managed service). It is not
serialized into projects, project packages or a database. Session identifiers
are correlation keys for the existing local/single-user trust boundary, not
credentials or a multi-user authorization scheme.
"""
from __future__ import annotations

import time
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, StringConstraints, field_validator, model_validator

from .transient_sessions import (TransientSessions, MAX_SEQUENCE, TTL_SECONDS, CLOSE_GRACE_SECONDS,
                                 MAX_LIVE, MAX_LIVE_PER_PROJECT, MAX_SLOTS, MAX_SLOTS_PER_PROJECT)
from .schemas import StrictModel

MAX_BODY = 16 * 1024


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


class DesktopSessions:
    def __init__(self, clock=time.monotonic):
        self._entries = TransientSessions[DesktopUpdate]("desktop session", clock)

    @staticmethod
    def _describe(sid, entry, versions):
        snapshot = entry.value
        active = snapshot.active_layer
        state = "unbound"
        if active and active.geospace_layer_id is not None:
            state = ("matched" if versions.get(active.geospace_layer_id) == active.geospace_resource_version
                     else "stale")
        # "matched" compares a previously sent snapshot's version only. It
        # never asserts that edits/selection on the native desktop were sent.
        return {**snapshot.model_dump(mode="json"), "session_id": sid, "binding_state": state,
                "updated_at": entry.updated_at}

    def put(self, project, sid, update):
        entry = self._entries.put(project.id, sid, update)
        return self._describe(sid, entry, {layer.id:layer.resource.version for layer in project.layers})

    def close(self, project_id, sid):
        return self._entries.close(project_id, sid)

    def list(self, project):
        versions = {layer.id:layer.resource.version for layer in project.layers}
        return [self._describe(sid, entry, versions) for sid, entry in self._entries.active(project.id)]
