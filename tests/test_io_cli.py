import csv
from decimal import Decimal

from ledger_recon.cli import main
from ledger_recon.io_csv import load_bank, load_ledger


def write(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows(rows)


def test_quickbooks_and_xero_presets(tmp_path):
    qb = tmp_path / "qb.csv"
    write(qb, [["Date", "Ref No.", "Payee", "Memo", "Payment", "Deposit", "Balance"],
               ["03/01/2026", "1001", "Harbor Property Mgmt", "rent", "2,400.00", "", "7,600.00"],
               ["03/02/2026", "", "Acme Corp", "Inv 1040", "", "1,000.00", "8,600.00"]])
    got = load_ledger(qb)
    assert [t.amount for t in got.txns] == [Decimal("-2400.00"), Decimal("1000.00")]
    assert got.txns[0].check_no == "1001" and got.end_balance == Decimal("8600.00")
    xero = tmp_path / "xero.csv"
    write(xero, [["Date", "Amount", "Payee", "Description", "Reference"],
                 ["2026-03-05", "-42.10", "Joe's Coffee", "beans", "INV-7"]])
    got = load_ledger(xero)
    assert got.txns[0].amount == Decimal("-42.10") and got.txns[0].payee == "Joe's Coffee"


def test_bank_csv_with_map_and_negate(tmp_path):
    p = tmp_path / "card.csv"
    write(p, [["Trans Date", "Merchant", "Charge"], ["2026-03-04", "SHELL OIL 1", "(40.00)"],
              ["2026-03-03", "STAPLES 9", "12.50"]])
    got = load_bank(p, {"date": "Trans Date", "payee": "Merchant", "amount": "Charge", "negate": True})
    assert [t.amount for t in got.txns] == [Decimal("40.00"), Decimal("-12.50")]


def test_demo_end_to_end(tmp_path, capsys):
    assert main(["demo", "--seed", "3", "--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "Bank reconciliation, period ending" in out
    for name in ("matches.csv", "exceptions.csv", "rec.txt", "report.html"):
        assert (tmp_path / name).stat().st_size > 0
    html = (tmp_path / "report.html").read_text(encoding="utf-8")
    assert "__DATA__" not in html and "backdrop-filter" in html


def test_match_command_with_ofx_equals_csv(tmp_path):
    main(["demo", "--seed", "9", "--out", str(tmp_path / "a")])
    main(["demo", "--seed", "9", "--ofx", "--out", str(tmp_path / "b")])
    a = (tmp_path / "a" / "rec.txt").read_text(encoding="utf-8")
    b = (tmp_path / "b" / "rec.txt").read_text(encoding="utf-8")
    assert a == b


def test_eval_reports_high_scores():
    from ledger_recon.evaluate import run_eval

    r = run_eval(range(1, 4))
    assert r["pairs"].precision > 0.95 and r["pairs"].recall > 0.9
