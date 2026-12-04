import time

from ledger_recon.subset import bounded_subset_sum


def test_finds_exact_and_tolerance_solutions():
    vals = [12000, 22500, 4999, 30000, 7550]
    res = bounded_subset_sum(vals, 34500, 34500)
    assert (0, 1) in res.solutions and res.complete
    res = bounded_subset_sum(vals, 34000, 34600)  # fee band
    assert all(34000 <= sum(vals[i] for i in s) <= 34600 for s in res.solutions)


def test_respects_size_bounds():
    vals = [100] * 10
    res = bounded_subset_sum(vals, 500, 500, min_size=2, max_size=4)
    assert res.solutions == []
    res = bounded_subset_sum(vals, 300, 300, min_size=2, max_size=4, max_solutions=10_000)
    assert res.solutions and all(len(s) == 3 for s in res.solutions)


def test_candidate_cap_is_enforced_and_flagged():
    vals = [1] * 15 + [999, 1000]  # the only solution needs items past the cap
    res = bounded_subset_sum(vals, 1999, 1999, max_candidates=15)
    assert res.capped_candidates and not res.complete
    assert res.solutions == []


def test_time_and_size_budget_stop_blowup():
    vals = [1000 + 7 * i for i in range(40)]
    t0 = time.perf_counter()
    res = bounded_subset_sum(vals, 1, 2, max_size=20, max_candidates=40, time_budget=0.05, enum_cap=20_000)
    assert time.perf_counter() - t0 < 1.0
    assert not res.complete and (res.timed_out or res.hit_enum_cap)
    assert res.enumerated <= 2 * 20_000


def test_rejects_negative_values():
    import pytest

    with pytest.raises(ValueError):
        bounded_subset_sum([-1, 2], 1, 1)
