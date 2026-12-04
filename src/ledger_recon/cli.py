"""ledger-recon command line: match, demo, eval."""

from __future__ import annotations

import argparse
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

from .engine import reconcile
from .io_csv import load_bank, load_ledger, load_map
from .models import Config
from .money import parse_amount, total
from .rec import build_rec
from .report import write_all


def run_match(bank_path, ledger_path, map_path=None, out="recon-out", opening=None, bank_end=None,
              book_end=None, period_end=None, assignment="hungarian", quiet=False) -> int:
    mp = load_map(map_path)
    bank = load_bank(bank_path, mp.get("bank"))
    book = load_ledger(ledger_path, mp.get("ledger"))
    pe = period_end or mp.get("period_end") or bank.end
    if isinstance(pe, str):
        pe = date.fromisoformat(pe)
    open_bal = parse_amount(str(opening if opening is not None else mp.get("opening_balance", "0")))
    bank_bal = parse_amount(bank_end) if bank_end else bank.end_balance
    book_bal = parse_amount(book_end) if book_end else book.end_balance
    if bank_bal is None:
        bank_bal = open_bal + total(bank.txns)
    if book_bal is None:
        book_bal = open_bal + total(book.txns)
    res = reconcile(bank.txns, book.txns, Config(period_end=pe, assignment=assignment))
    rec = build_rec(res, bank_bal, book_bal)
    paths = write_all(res, rec, out, {"bank": bank.source, "ledger": book.source})
    if not quiet:
        print(rec.text())
        st = res.stats
        print(f"\n{len(res.matches)} matches, {len(res.exceptions)} exceptions. Subset searches: "
              f"{st.get('subset_searches', 0)}, hit a cap: {st.get('subset_incomplete', 0)}.")
        for k, p in paths.items():
            print(f"  {k:<10} {p}")
    return 0 if rec.ties or rec.explained else 2


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ledger-recon", description="Reconcile a bank statement against a ledger.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("match", help="reconcile a bank statement (CSV/OFX/QFX) against a ledger CSV")
    m.add_argument("bank")
    m.add_argument("ledger")
    m.add_argument("--map", help="YAML column map (bank:, ledger:, period_end:, opening_balance:)")
    m.add_argument("--out", default="recon-out", help="output folder (default: recon-out)")
    m.add_argument("--opening", help="opening balance used when a file has no balance column")
    m.add_argument("--bank-end", help="statement ending balance (overrides the file)")
    m.add_argument("--book-end", help="ledger ending balance (overrides the file)")
    m.add_argument("--period-end", type=date.fromisoformat, help="statement end date, YYYY-MM-DD")
    m.add_argument("--assignment", choices=["hungarian", "greedy"], default="hungarian")
    d = sub.add_parser("demo", help="generate a synthetic month and reconcile it end to end")
    d.add_argument("--seed", type=int, default=7)
    d.add_argument("--out", default="demo-out")
    d.add_argument("--ofx", action="store_true", help="read the bank side from the generated OFX file")
    e = sub.add_parser("eval", help="precision/recall against generator ground truth")
    e.add_argument("--seeds", type=int, default=20)
    a = ap.parse_args(argv)

    if a.cmd == "match":
        return run_match(a.bank, a.ledger, a.map, a.out, a.opening, a.bank_end, a.book_end, a.period_end,
                         a.assignment)
    if a.cmd == "demo":
        from .generator import generate, write_files

        sc = generate(a.seed)
        files = write_files(sc, Path(a.out) / "input")
        print(f"Generated a synthetic month (seed {a.seed}) in {files['bank'].parent}\n")
        bank_in = files["ofx"] if a.ofx else files["bank"]
        return run_match(bank_in, files["ledger"], files["map"], Path(a.out), opening=Decimal(sc.opening))
    from .evaluate import report

    print(report(range(1, a.seeds + 1)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
