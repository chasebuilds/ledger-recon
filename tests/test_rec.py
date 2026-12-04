from decimal import Decimal

from ledger_recon.engine import reconcile
from ledger_recon.generator import generate
from ledger_recon.models import Config
from ledger_recon.money import total
from ledger_recon.rec import build_rec


def rec_for(sc):
    res = reconcile(sc.bank, sc.book, Config(period_end=sc.end))
    return build_rec(res, sc.opening + total(sc.bank), sc.opening + total(sc.book))


def test_rec_ties_out_without_keying_errors():
    for seed in range(1, 8):
        rec = rec_for(generate(seed, transposition=False))
        assert rec.ties, rec.text()
        assert rec.adjusted_bank == rec.adjusted_book
        assert "Ties out: YES" in rec.text()


def test_transposition_leaves_exact_explained_difference():
    sc = generate(4)
    rec = rec_for(sc)
    assert not rec.ties
    assert rec.explained and rec.difference == rec.review_net != 0
    assert rec.difference % Decimal("0.09") == 0  # digit swaps differ by a multiple of 9 cents


def test_wrong_balance_does_not_tie():
    sc = generate(2, transposition=False)
    res = reconcile(sc.bank, sc.book, Config(period_end=sc.end))
    rec = build_rec(res, sc.opening + total(sc.bank) + Decimal("10.00"), sc.opening + total(sc.book))
    assert not rec.ties and not rec.explained
    assert rec.difference == Decimal("10.00")
