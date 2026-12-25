"""Opt-in, project-scoped camera/selection envelopes; never desktop feature data.

All callers send x/y axis order, even for authorities that publish latitude first.
Source envelopes stay intact. A second, densified CRS84 envelope lets consumers
zoom without interpreting EPSG coordinate units. This is NOT project map state.
"""
from __future__ import annotations

import math
import time
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator
from pyproj import CRS, Transformer
from pyproj.enums import TransformDirection
from pyproj.exceptions import ProjError

from .registry import ToolError
from .schemas import StrictModel
from .transient_sessions import MAX_SEQUENCE, TransientSessions


MAX_BODY = 4096
DENSIFY = 21
MIN_SELECTION_SPAN = 0.0002  # degrees, display only (not a geometry or measurement)
ROUNDING = 1e-8              # roughly millimetre-scale longitude/latitude roundoff
ROUND_TRIP_METRES = 1.0       # reject the wrong projection branch, not datum/float noise
Host = Literal["geospace-web", "qgis", "arcgis-pro"]
MapCRS = Annotated[str, StringConstraints(strict=True, pattern=r"^(EPSG:[1-9][0-9]{2,5}|OGC:CRS84)$")]
Coordinate = Annotated[float, Field(strict=True, allow_inf_nan=False, ge=-1e10, le=1e10)]
Extent = tuple[Coordinate, Coordinate, Coordinate, Coordinate]
PositiveCount = Annotated[int, Field(strict=True, ge=1, le=MAX_SEQUENCE)]


class MapLinkView(StrictModel):
    crs: MapCRS
    extent: Extent


class MapLinkUpdate(StrictModel):
    host: Host
    sequence: PositiveCount
    kind: Literal["viewport", "selection"]
    view: MapLinkView
    selection_count: PositiveCount | None = None

    @model_validator(mode="before")
    @classmethod
    def no_null_count(cls, value):
        if isinstance(value, dict) and "selection_count" in value and value["selection_count"] is None:
            raise ValueError("omit selection_count for viewport; use a positive count for selection")
        return value

    @model_validator(mode="after")
    def validate_kind(self):
        if self.kind == "selection" and self.selection_count is None:
            raise ValueError("selection requires a positive count")
        if self.kind == "viewport" and self.selection_count is not None:
            raise ValueError("viewport must not include a selection count")
        west, south, east, north = self.view.extent
        if west > east or south > north:
            raise ValueError("reversed and antimeridian envelopes are unsupported")
        if self.kind == "viewport" and (west == east or south == north):
            raise ValueError("viewport must have positive width and height")
        return self


class NormalizedLink(MapLinkUpdate):
    wgs84_extent: Extent


class MapLinkRecord(NormalizedLink):
    session_id: str
    updated_at: str


class MapLinkList(StrictModel):
    links: list[MapLinkRecord]


class CloseLink(StrictModel):
    pass


class ClosedLink(StrictModel):
    closed: Literal[True]


@lru_cache(maxsize=64)
def _projection(code: str):
    source = CRS.from_user_input(code)
    if (source.is_compound or len(source.axis_info) != 2 or not (source.is_geographic or source.is_projected)
            or source.area_of_use is None):
        raise ToolError("map link requires a known horizontal 2D CRS and area of use", 422)
    # +over prevents Mercator x=21,000,000 from silently wrapping to the Americas.
    # PROJ >= 9 is required for force_over; fail closed on unsupported installs.
    tx = Transformer.from_crs(source, "OGC:CRS84", always_xy=True, allow_ballpark=False, force_over=True)
    return source, tx


def _inside(w, s, e, n, area):
    aw, ab, ae, at = area.bounds
    if s < ab - ROUNDING or n > at + ROUNDING:
        return False
    if aw <= ae:
        return w >= aw - ROUNDING and e <= ae + ROUNDING
    # Some authoritative areas of use straddle 180. The *actual* single-part
    # viewport must fit wholly on one side; it cannot span the excluded area.
    return w >= aw - ROUNDING or e <= ae + ROUNDING


def _check_projected_branch(source, tx, extent):
    """Reject periodic/projected aliases that happen to land inside the CRS area.

    A northing of 43,000,000 m in UTM 50N inversely projects inside zone 50
    but its forward projection is only ~3,008,140 m. A WGS84 box alone cannot
    distinguish these two branches. Probe corners, densified edges and interior
    with the SAME selected operation in inverse direction (no guessed datum).
    """
    a, b, c, d = extent
    coords = set()
    segments = DENSIFY + 1
    for i in range(segments + 1):
        x, y = a + (c - a) * i / segments, b + (d - b) * i / segments
        coords.update(((x, b), (x, d), (a, y), (c, y)))
    for fx in (.25, .5, .75):
        for fy in (.25, .5, .75):
            coords.add((a + (c - a) * fx, b + (d - b) * fy))
    xs, ys = zip(*coords)
    longs, lats = tx.transform(xs, ys, errcheck=True)
    rx, ry = tx.transform(longs, lats, direction=TransformDirection.INVERSE, errcheck=True)
    # Axis factors for a 2D projected CRS are in metres per native linear unit.
    # Distinct axes need not have the same direction/order; choose the tighter
    # tolerance for the rare mixed-unit case rather than inferring an axis swap.
    units = [axis.unit_conversion_factor for axis in source.axis_info]
    if not all(u and math.isfinite(u) and u > 0 for u in units):
        raise ToolError("projected CRS has unknown horizontal units", 422)
    tolerance = ROUND_TRIP_METRES / max(units)
    area = source.area_of_use
    for x, y, lon, lat, px, py in zip(xs, ys, longs, lats, rx, ry):
        if not (math.isfinite(lon) and math.isfinite(lat) and -180 - ROUNDING <= lon <= 180 + ROUNDING
                and -90 - ROUNDING <= lat <= 90 + ROUNDING and _inside(lon, lat, lon, lat, area)):
            raise ToolError("map-link samples exceed the world or source CRS area of use", 422)
        if not (math.isclose(x, px, rel_tol=1e-11, abs_tol=tolerance) and
                math.isclose(y, py, rel_tol=1e-11, abs_tol=tolerance)):
            raise ToolError("map-link source coordinates do not round-trip to the same projection branch", 422)
    return min(longs), min(lats), max(longs), max(lats)


def _pad(lo, hi, limit):
    """Expand tiny selection axes only, shifting inward near world boundaries."""
    if hi - lo >= MIN_SELECTION_SPAN:
        return lo, hi
    start = max(-limit, min(limit - MIN_SELECTION_SPAN, (lo + hi - MIN_SELECTION_SPAN) / 2))
    return start, min(limit, start + MIN_SELECTION_SPAN)


def as_wgs84(view: MapLinkView, *, selection: bool) -> Extent:
    try:
        source, tx = _projection(view.crs)
        a, b, c, d = view.extent
        if source.is_geographic:
            # Use the declared angular units, including geographic CRSs in grads.
            half_turn = math.pi / source.axis_info[0].unit_conversion_factor
            if not (-half_turn <= a <= c <= half_turn and -half_turn / 2 <= b <= d <= half_turn / 2):
                raise ToolError("geographic coordinates exceed their world bounds", 422)
        sampled = _check_projected_branch(source, tx, view.extent) if source.is_projected else None
        try:
            envelope = tx.transform_bounds(a, b, c, d, densify_pts=DENSIFY, errcheck=True)
        except ProjError:
            if sampled is None:
                raise
            # For some local CRSs (e.g. New York Long Island EPSG:2263), PROJ's
            # global pole probes can set an out-of-domain flag even though all
            # local samples and the computed bounds are correct. Accept ONLY if
            # its complete envelope agrees with independently transformed, strictly
            # checked and round-tripped samples. Never replace an invalid transform.
            envelope = tx.transform_bounds(a, b, c, d, densify_pts=DENSIFY, errcheck=False)
            if not all(math.isclose(p, q, rel_tol=0, abs_tol=ROUNDING) for p, q in zip(envelope, sampled)):
                raise ToolError("projected envelope could not be independently verified", 422)
        w, s, e, n = envelope
        if not all(math.isfinite(x) for x in (w, s, e, n)) or not (
            -180 - ROUNDING <= w <= e <= 180 + ROUNDING and -90 - ROUNDING <= s <= n <= 90 + ROUNDING
        ):
            raise ToolError("invalid, wrapped or antimeridian map-link extent", 422)
        # The three hosts accept a local camera envelope only, never a world
        # overview or the ambiguous long vs short arc across the date line.
        if e - w >= 180:
            raise ToolError("map links require a single envelope narrower than 180 degrees", 422)
        if not _inside(w, s, e, n, source.area_of_use):
            raise ToolError("map-link extent is outside the source CRS area of use", 422)
    except ToolError:
        raise
    except (ProjError, ValueError, ArithmeticError) as exc:
        raise ToolError("map-link CRS or extent cannot be transformed without guessing", 422) from exc
    w, s, e, n = max(-180., w), max(-90., s), min(180., e), min(90., n)
    if selection:
        w, e = _pad(w, e, 180.)
        s, n = _pad(s, n, 90.)
    elif w >= e or s >= n:
        raise ToolError("viewport collapsed during transformation", 422)
    return w, s, e, n


class MapLinks:
    def __init__(self, clock=time.monotonic):
        self._entries = TransientSessions[NormalizedLink]("map link", clock)

    @staticmethod
    def _record(sid, entry):
        return MapLinkRecord(**entry.value.model_dump(exclude_none=True), session_id=sid, updated_at=entry.updated_at)

    def put(self, project_id, sid, update: MapLinkUpdate):
        extent = as_wgs84(update.view, selection=update.kind == "selection")
        normalized = NormalizedLink(**update.model_dump(exclude_none=True), wgs84_extent=extent)
        return self._record(sid, self._entries.put(project_id, sid, normalized))

    def list(self, project_id):
        return [self._record(sid, entry) for sid, entry in self._entries.active(project_id)]

    def close(self, project_id, sid):
        return self._entries.close(project_id, sid)
