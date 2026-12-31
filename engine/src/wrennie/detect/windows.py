"""Sliding analysis windows over an absolute sample index."""

from __future__ import annotations

from collections.abc import Iterator


class Windower:
    """Yield the start sample of each full window as audio arrives.

    With a 3-second window and a 1.5-second hop, every moment is heard by two windows, so a
    call that straddles a boundary is still scored on its whole sound.
    """

    def __init__(self, window_samples: int, hop_samples: int, start_sample: int = 0) -> None:
        if window_samples <= 0 or hop_samples <= 0:
            raise ValueError("window and hop must be positive")
        self.window = window_samples
        self.hop = hop_samples
        self.next_start = start_sample

    def ready(self, available_end: int) -> Iterator[int]:
        """Start indices of windows fully inside [.., available_end)."""
        while self.next_start + self.window <= available_end:
            yield self.take()

    def take(self) -> int:
        """The start index of the next window, which counts as dealt with from here on."""
        start = self.next_start
        self.next_start += self.hop
        return start

    def tail(self, available_end: int, min_samples: int) -> int | None:
        """At the end of a stream: the start of a final partial window worth scoring, if any."""
        remaining = available_end - self.next_start
        if remaining >= min_samples:
            start = self.next_start
            self.next_start = available_end
            return start
        return None

    def skip_to(self, sample: int) -> None:
        """Jump forward after audio was lost (for example when analysis fell behind)."""
        if sample > self.next_start:
            self.next_start = sample
