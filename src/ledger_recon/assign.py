"""Global one-to-one assignment: Hungarian (Kuhn-Munkres) per connected component, plus greedy baseline."""

from __future__ import annotations

import math


def hungarian(cost: list[list[float]]) -> list[int]:
    """Min-cost assignment for an n x m matrix with n <= m. Returns column index for each row."""
    n, m = len(cost), len(cost[0]) if cost else 0
    if n > m:
        raise ValueError("need rows <= cols")
    u, v, p, way = [0.0] * (n + 1), [0.0] * (m + 1), [0] * (m + 1), [0] * (m + 1)
    for i in range(1, n + 1):
        p[0], j0 = i, 0
        minv, used = [math.inf] * (m + 1), [False] * (m + 1)
        while True:
            used[j0] = True
            i0, delta, j1 = p[j0], math.inf, 0
            for j in range(1, m + 1):
                if not used[j]:
                    cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j], way[j] = cur, j0
                    if minv[j] < delta:
                        delta, j1 = minv[j], j
            for j in range(m + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while j0:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
    res = [-1] * n
    for j in range(1, m + 1):
        if p[j]:
            res[p[j] - 1] = j - 1
    return res


def _components(edges: dict[tuple[int, int], float]):
    parent: dict = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in edges:
        parent[find(("a", a))] = find(("b", b))
    comps: dict = {}
    for a, b in edges:
        comps.setdefault(find(("a", a)), set()).add((a, b))
    return list(comps.values())


def max_weight_matching(edges: dict[tuple[int, int], float]) -> list[tuple[int, int]]:
    """Maximum total weight one-to-one matching on a sparse bipartite graph (weights > 0).

    Non-edges cost 0, so leaving a node unmatched is always allowed. Components are solved
    independently, which keeps each Hungarian run small.
    """
    chosen = []
    for comp in _components(edges):
        rows = sorted({a for a, _ in comp})
        cols = sorted({b for _, b in comp})
        flip = len(rows) > len(cols)
        if flip:
            rows, cols = cols, rows
        cost = [[-edges.get((c, r) if flip else (r, c), 0.0) for c in cols] for r in rows]
        for ri, ci in enumerate(hungarian(cost)):
            pair = (cols[ci], rows[ri]) if flip else (rows[ri], cols[ci])
            if ci >= 0 and pair in edges:
                chosen.append(pair)
    return sorted(chosen)


def greedy_matching(edges: dict[tuple[int, int], float]) -> list[tuple[int, int]]:
    """Take the highest-weight edge whose endpoints are both free. 1/2-approximation of the optimum."""
    used_a, used_b, chosen = set(), set(), []
    for (a, b), _w in sorted(edges.items(), key=lambda kv: (-kv[1], kv[0])):
        if a not in used_a and b not in used_b:
            used_a.add(a)
            used_b.add(b)
            chosen.append((a, b))
    return sorted(chosen)
