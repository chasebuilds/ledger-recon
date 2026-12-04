import ast
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from ledger_recon.engine import reconcile
from ledger_recon.generator import generate
from ledger_recon.models import Config, Txn
from ledger_recon.money import parse_amount, total
from ledger_recon.rec import build_rec

PKG = Path(__file__).resolve().parents[1] / "src" / "ledger_recon"


def test_parse_amount_forms():
    assert parse_amount("$1,234.56") == Decimal("1234.56")
    assert parse_amount("(45.10)") == Decimal("-45.10")
    assert parse_amount("12.00-") == Decimal("-12.00")
    assert parse_amount("-0.1") == Decimal("-0.10")
    assert parse_amount(5) == Decimal("5.00")


def test_floats_rejected_everywhere():
    with pytest.raises(TypeError):
        parse_amount(0.1)
    with pytest.raises(TypeError):
        Txn("x", "bank", date(2026, 1, 1), 1.5, "p")


def test_no_float_conversion_in_source():
    for f in PKG.glob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "float":
                pytest.fail(f"float() call in {f.name}:{node.lineno}")


def test_all_money_outputs_are_decimal():
    sc = generate(5)
    res = reconcile(sc.bank, sc.book, Config(period_end=sc.end))
    rec = build_rec(res, sc.opening + total(sc.bank), sc.opening + total(sc.book))
    vals = [t.amount for t in sc.bank + sc.book] + [m.residual for m in res.matches]
    vals += [rec.bank_balance, rec.book_balance, rec.adjusted_bank, rec.adjusted_book, rec.difference, rec.review_net]
    vals += [ln.amount for ln in rec.bank_lines + rec.book_lines]
    assert all(type(v) is Decimal for v in vals)
    assert all(v == v.quantize(Decimal("0.01")) for v in vals)
