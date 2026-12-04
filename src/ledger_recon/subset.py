"""Bounded subset-sum over integer cents, meet-in-the-middle, with candidate, size, and time caps."""

from __future__ import annotations

import time
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from itertools import combinations


@dataclass
class SubsetSearch:
    solutions: list[tuple[int, ...]] = field(default_factory=list)
    enumerated: int = 0
    capped_candidates: bool = False
    timed_out: bool = False
    hit_enum_cap: bool = False

    @property
    def complete(self) -> bool:
        return not (self.capped_candidates or self.timed_out or self.hit_enum_cap)


def _half(values, offset, max_size, deadline, cap, out: SubsetSearch):
    subs = []
    for r in range(max_size + 1):
        for combo in combinations(range(len(values)), r):
            subs.append((sum(values[i] for i in combo), tuple(i + offset for i in combo)))
            if len(subs) % 512 == 0 and time.perf_counter() > deadline:
                out.timed_out = True
                return subs
            if len(subs) >= cap:
                out.hit_enum_cap = True
                return subs
    return subs


def bounded_subset_sum(
    values: list[int], lo: int, hi: int, *, min_size: int = 2, max_size: int = 6, max_candidates: int = 16,
    time_budget: float = 0.25, max_solutions: int = 64, enum_cap: int = 50_000,
) -> SubsetSearch:
    """Find index subsets of `values` (non-negative cents) whose sum lies in [lo, hi].

    Bounds: only the first `max_candidates` values are used (caller orders by relevance), subsets
    hold at most `max_size` items, each half enumerates at most `enum_cap` subsets, and the search
    stops after `time_budget` seconds or `max_solutions` hits. Flags on the result say which cap hit.
    """
    out = SubsetSearch()
    if any(v < 0 for v in values):
        raise ValueError("values must be non-negative cents")
    if len(values) > max_candidates:
        values, out.capped_candidates = values[:max_candidates], True
    deadline = time.perf_counter() + time_budget
    k = len(values) // 2
    left = _half(values[:k], 0, max_size, deadline, enum_cap, out)
    right = sorted(_half(values[k:], k, max_size, deadline, enum_cap, out), key=lambda s: s[0])
    out.enumerated = len(left) + len(right)
    sums = [s for s, _ in right]
    for n, (sa, ia) in enumerate(left):
        if n % 256 == 0 and time.perf_counter() > deadline:
            out.timed_out = True
            break
        for j in range(bisect_left(sums, lo - sa), bisect_right(sums, hi - sa)):
            idx = ia + right[j][1]
            if min_size <= len(idx) <= max_size:
                out.solutions.append(tuple(sorted(idx)))
                if len(out.solutions) >= max_solutions:
                    return out
    return out
