"""Merging per-window hits into events: one row per singing bout, not per 3-second chunk."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from ..likely import POSSIBLE, UNLIKELY

Snapshot = Callable[[], tuple[np.ndarray, int] | None]  # -> (samples, clip_start_ms)


@dataclass
class _OpenEvent:
    label_idx: int
    start_ms: int
    end_ms: int
    hits: int
    conf_sum: float
    max_conf: float
    best_start_ms: int
    clip: np.ndarray | None
    clip_start_ms: int | None
    mark: str  # how likely its bird is here this week (``wrennie.likely.mark``)


@dataclass(frozen=True)
class ClosedEvent:
    label_idx: int
    start_ms: int
    end_ms: int
    hits: int
    max_conf: float
    mean_conf: float
    best_start_ms: int
    clip: np.ndarray | None
    clip_start_ms: int | None
    status: str  # 'confirmed' or 'unconfirmed'
    flags: tuple[str, ...]
    strong: bool = False  # clear by itself (enough hits, or one very sure), likely here or not


def settle(
    status: str,
    flags: tuple[str, ...],
    species_id: int,
    standing: tuple[set[int], set[int], set[int], set[int]],
    *,
    strong: bool | None = None,
) -> tuple[str, tuple[str, ...]]:
    """An event's status once the station's history has its say.

    ``standing`` is (established, doubted, allowed, listed), from ``store.queries.species_standing``;
    ``strong`` says whether the event was clear by itself (unless given, a "confirmed" one was).
    A bird known here counts on a single detection (marked "established"). One that is unlikely
    here this week is set aside, however clear, unless its owner has said yes to it near this time
    of year; one that is only possible waits for a yes, unless it is on the list already
    (``wrennie.likely``). And nothing counts of a bird its owner has said is never here: what would
    have is marked "doubted", so it can be given back.
    """
    established, doubted, allowed, listed = standing
    if strong is None:
        strong = status == "confirmed"
    if UNLIKELY in flags and species_id not in allowed:
        return "unconfirmed", flags
    if POSSIBLE in flags and species_id not in listed:
        return "unconfirmed", flags
    if not strong:
        if species_id not in established:
            return "unconfirmed", flags
        flags = (*flags, "established")
    if species_id in doubted:
        return "unconfirmed", (*flags, "doubted")
    return "confirmed", flags


class EventBuilder:
    """Open, extend and close events per species.

    A hit extends the species' open event if it starts within ``gap_ms`` of the event's
    end; otherwise the old event closes and a new one opens. An event counts
    ("confirmed") when it has at least ``min_hits`` hits or one hit scoring at least
    ``single_hit_conf``; anything weaker is kept as "unconfirmed" for review.
    """

    def __init__(self, gap_ms: int = 10_000, min_hits: int = 2, single_hit_conf: float = 0.85) -> None:
        self.gap_ms = gap_ms
        self.min_hits = min_hits
        self.single_hit_conf = single_hit_conf
        self._open: dict[int, _OpenEvent] = {}

    @property
    def open_count(self) -> int:
        return len(self._open)

    def add(
        self,
        label_idx: int,
        start_ms: int,
        end_ms: int,
        conf: float,
        snapshot: Snapshot | None = None,
        mark: str = "",
    ) -> list[ClosedEvent]:
        closed: list[ClosedEvent] = []
        ev = self._open.get(label_idx)
        if ev is not None and start_ms - ev.end_ms > self.gap_ms:
            closed.append(self._close(self._open.pop(label_idx)))
            ev = None
        if ev is None:
            clip = snapshot() if snapshot else None
            self._open[label_idx] = _OpenEvent(
                label_idx=label_idx,
                start_ms=start_ms,
                end_ms=end_ms,
                hits=1,
                conf_sum=conf,
                max_conf=conf,
                best_start_ms=start_ms,
                clip=clip[0] if clip else None,
                clip_start_ms=clip[1] if clip else None,
                mark=mark,
            )
            return closed
        ev.end_ms = max(ev.end_ms, end_ms)
        ev.hits += 1
        ev.conf_sum += conf
        if conf > ev.max_conf:
            ev.max_conf = conf
            ev.best_start_ms = start_ms
            clip = snapshot() if snapshot else None
            if clip:
                ev.clip, ev.clip_start_ms = clip
        return closed

    def best_start_ms(self, label_idx: int) -> int | None:
        """When the clearest window of this class's open event began (None: no event is open)."""
        ev = self._open.get(label_idx)
        return ev.best_start_ms if ev is not None else None

    def replace_clip(self, label_idx: int, best_start_ms: int, clip: np.ndarray, clip_start_ms: int) -> bool:
        """Give the open event its clip, if its clearest window is still the one the clip is of."""
        ev = self._open.get(label_idx)
        if ev is None or ev.best_start_ms != best_start_ms:
            return False
        ev.clip, ev.clip_start_ms = clip, clip_start_ms
        return True

    def close_due(self, now_ms: int) -> list[ClosedEvent]:
        """Close every event that has been silent for longer than the gap."""
        due = [k for k, ev in self._open.items() if now_ms - ev.end_ms > self.gap_ms]
        return [self._close(self._open.pop(k)) for k in sorted(due, key=lambda k: self._open[k].start_ms)]

    def close_all(self) -> list[ClosedEvent]:
        events = sorted(self._open.values(), key=lambda ev: ev.start_ms)
        self._open.clear()
        return [self._close(ev) for ev in events]

    def _close(self, ev: _OpenEvent) -> ClosedEvent:
        strong = ev.hits >= self.min_hits or ev.max_conf >= self.single_hit_conf
        flags = (ev.mark,) if ev.mark else ()
        return ClosedEvent(
            label_idx=ev.label_idx,
            start_ms=ev.start_ms,
            end_ms=ev.end_ms,
            hits=ev.hits,
            max_conf=ev.max_conf,
            mean_conf=ev.conf_sum / ev.hits,
            best_start_ms=ev.best_start_ms,
            clip=ev.clip,
            clip_start_ms=ev.clip_start_ms,
            status="confirmed" if strong and not ev.mark else "unconfirmed",
            flags=flags,
            strong=strong,
        )
