"""Bounded, ordered, in-memory session slots. Never persist these snapshots.

Every owner constructs its own registry: project camera beacons and voluntarily
shared desktop metadata cannot discover one another or consume each other's slots.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import Lock
from typing import Generic, Protocol, TypeVar

from .registry import ToolError

TTL_SECONDS = 90
CLOSE_GRACE_SECONDS = 180
MAX_LIVE = 64
MAX_LIVE_PER_PROJECT = 8
MAX_SLOTS = 256  # live + tombstones; do not evict an unexpired tombstone
MAX_SLOTS_PER_PROJECT = 32
MAX_SEQUENCE = 2**53 - 1


class Sequenced(Protocol):
    host: str
    sequence: int


T = TypeVar("T", bound=Sequenced)


@dataclass(frozen=True)
class Snapshot(Generic[T]):
    value: T
    updated_at: str


@dataclass(frozen=True)
class _Slot(Generic[T]):
    expires: float
    snapshot: Snapshot[T] | None = None


class TransientSessions(Generic[T]):
    def __init__(self, label: str, clock=time.monotonic):
        self._label = label
        self._clock = clock
        self._lock = Lock()
        self._slots: dict[tuple[str, str], _Slot[T]] = {}

    def _prune(self, now):
        for key, slot in list(self._slots.items()):
            if slot.expires <= now and slot.snapshot is not None:
                self._slots[key] = slot = _Slot(slot.expires + CLOSE_GRACE_SECONDS)
            if slot.expires <= now:
                del self._slots[key]

    def _can_reserve(self, project_id, *, live):
        local = [slot for (pid, _), slot in self._slots.items() if pid == project_id]
        if len(self._slots) >= MAX_SLOTS or len(local) >= MAX_SLOTS_PER_PROJECT:
            raise ToolError(f"{self._label} capacity reached; retry later", 429)
        if live and (sum(s.snapshot is not None for s in self._slots.values()) >= MAX_LIVE or
                     sum(s.snapshot is not None for s in local) >= MAX_LIVE_PER_PROJECT):
            raise ToolError(f"too many live {self._label}s", 429)

    def put(self, project_id: str, sid: str, update: T) -> Snapshot[T]:
        with self._lock:
            now = self._clock()
            self._prune(now)
            key = project_id, sid
            slot = self._slots.get(key)
            if slot is None:
                self._can_reserve(project_id, live=True)
            else:
                snapshot = slot.snapshot
                if snapshot is None:
                    raise ToolError(f"{self._label} expired or closed; open a new session", 409)
                last = snapshot.value
                if last.host != update.host:
                    raise ToolError(f"{self._label} host mismatch", 409)
                if update.sequence < last.sequence or (update.sequence == last.sequence and update != last):
                    raise ToolError(f"{self._label} sequence is stale or conflicting", 409)
                if update.sequence == last.sequence:
                    return snapshot  # idempotent retry never extends TTL
            snapshot = Snapshot(update, datetime.now(timezone.utc).isoformat())
            self._slots[key] = _Slot(now + TTL_SECONDS, snapshot)
            return snapshot

    def close(self, project_id: str, sid: str):
        with self._lock:
            now = self._clock()
            self._prune(now)
            key = project_id, sid
            slot = self._slots.get(key)
            if slot is None:  # close can precede an in-flight first update
                self._can_reserve(project_id, live=False)
            if slot is None or slot.snapshot is not None:
                self._slots[key] = _Slot(now + CLOSE_GRACE_SECONDS)
        return {"closed": True}

    def active(self, project_id: str) -> list[tuple[str, Snapshot[T]]]:
        with self._lock:
            self._prune(self._clock())
            return [(sid, slot.snapshot) for (pid, sid), slot in sorted(self._slots.items())
                    if pid == project_id and slot.snapshot is not None]
