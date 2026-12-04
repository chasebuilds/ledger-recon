import itertools
import random

from ledger_recon.assign import greedy_matching, hungarian, max_weight_matching
from ledger_recon.engine import reconcile
from ledger_recon.generator import generate
from ledger_recon.models import Config


def brute_best(edges):
    rows = sorted({a for a, _ in edges})
    cols = sorted({b for _, b in edges})
    best = 0.0
    for perm in itertools.permutations(cols + [None] * len(rows), len(rows)):
        w = sum(edges.get((r, c), 0.0) for r, c in zip(rows, perm, strict=True) if c is not None)
        best = max(best, w)
    return best


def test_hungarian_is_optimal_on_random_graphs():
    rng = random.Random(1)
    for _ in range(40):
        edges = {(a, b): round(rng.random(), 3) for a in range(4) for b in range(4) if rng.random() < 0.6}
        if not edges:
            continue
        got = sum(edges[p] for p in max_weight_matching(edges))
        assert abs(got - brute_best(edges)) < 1e-9


def test_greedy_can_be_beaten():
    edges = {(0, 0): 0.9, (0, 1): 0.85, (1, 0): 0.8}
    assert sum(edges[p] for p in greedy_matching(edges)) == 0.9
    assert abs(sum(edges[p] for p in max_weight_matching(edges)) - 1.65) < 1e-9


def test_hungarian_rectangular():
    assert hungarian([[1, 0, 5]]) == [1]
    assert sorted(hungarian([[4, 1, 3], [2, 0, 5]])) in ([0, 1], [1, 0])


def test_every_transaction_used_at_most_once():
    for seed in (1, 2, 3, 4, 5):
        for hard in (False, True):
            sc = generate(seed, hard=hard)
            res = reconcile(sc.bank, sc.book, Config(period_end=sc.end))
            seen = [(t.side, t.id) for m in res.matches for t in (*m.bank, *m.book)]
            seen += [(e.txn.side, e.txn.id) for e in res.exceptions]
            assert len(seen) == len(set(seen))
            assert len(seen) == len(sc.bank) + len(sc.book)  # and every one is accounted for
