"""Standard bank reconciliation: adjusted bank balance vs adjusted book balance."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .models import DUP, FEE, REVIEW, TIMING, Result, Txn
from .money import ZERO, fmt, total


@dataclass
class Line:
    label: str
    amount: Decimal
    items: list[Txn]


@dataclass
class RecStatement:
    period_end: date
    bank_balance: Decimal
    book_balance: Decimal
    bank_lines: list[Line]
    book_lines: list[Line]
    review_bank: list[Txn]
    review_book: list[Txn]

    @property
    def adjusted_bank(self) -> Decimal:
        return self.bank_balance + sum((ln.amount for ln in self.bank_lines), ZERO)

    @property
    def adjusted_book(self) -> Decimal:
        return self.book_balance + sum((ln.amount for ln in self.book_lines), ZERO)

    @property
    def difference(self) -> Decimal:
        return self.adjusted_bank - self.adjusted_book

    @property
    def review_net(self) -> Decimal:
        """What the unresolved items would explain: bank-only review items belong on the book side."""
        return total(self.review_bank) - total(self.review_book)

    @property
    def ties(self) -> bool:
        return self.difference == ZERO

    @property
    def explained(self) -> bool:
        return self.difference == self.review_net

    def text(self) -> str:
        w = 46
        row = lambda label, amt: f"{label:<{w}}{fmt(amt, parens=True):>16}"  # noqa: E731
        out = [f"Bank reconciliation, period ending {self.period_end}", "",
               row("Balance per bank statement", self.bank_balance)]
        out += [row(f"  {ln.label} ({len(ln.items)})", ln.amount) for ln in self.bank_lines]
        out += [row("Adjusted bank balance", self.adjusted_bank), "", row("Balance per books", self.book_balance)]
        out += [row(f"  {ln.label} ({len(ln.items)})", ln.amount) for ln in self.book_lines]
        out += [row("Adjusted book balance", self.adjusted_book), "", row("Difference (bank - book)", self.difference)]
        if self.review_bank or self.review_book:
            n = len(self.review_bank) + len(self.review_book)
            out.append(row(f"  Items needing review, net ({n})", self.review_net))
            out.append(row("  Unexplained after review items", self.difference - self.review_net))
        verdict = "YES" if self.ties else ("NO, difference is fully covered by items needing review"
                                           if self.explained else "NO, unexplained difference")
        out += ["", f"Ties out: {verdict}"]
        return "\n".join(out)


def build_rec(result: Result, bank_balance: Decimal, book_balance: Decimal) -> RecStatement:
    by_cat: dict[tuple[str, str], list[Txn]] = {}
    for e in result.exceptions:
        by_cat.setdefault((e.txn.side, e.category), []).append(e.txn)
    timing = by_cat.get(("book", TIMING), [])
    dit = [t for t in timing if t.amount > 0]
    oc = [t for t in timing if t.amount < 0]
    feeint = by_cat.get(("bank", FEE), [])
    interest = [t for t in feeint if t.amount > 0]
    fees = [t for t in feeint if t.amount < 0]
    dups = by_cat.get(("book", DUP), [])
    netted = [m for m in result.matches if m.residual != ZERO]
    def line(base: str, amount: Decimal, items: list[Txn]) -> Line:
        return Line(f"{'Add' if amount >= 0 else 'Less'}: {base}", amount, items)

    bank_lines = [line("deposits in transit", total(dit), dit),
                  line("outstanding checks and payments", total(oc), oc)]
    book_lines = [
        line("interest not recorded", total(interest), interest),
        line("bank fees not recorded", total(fees), fees),
        line("processor fees netted in matches", -sum((m.residual for m in netted), ZERO),
             [t for m in netted for t in m.bank]),
        line("reversal of duplicate book entries", -total(dups), dups),
    ]
    return RecStatement(
        result.period_end, bank_balance, book_balance,
        [ln for ln in bank_lines if ln.items], [ln for ln in book_lines if ln.items],
        by_cat.get(("bank", REVIEW), []), by_cat.get(("book", REVIEW), []),
    )
