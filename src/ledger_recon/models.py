"""Core records: transactions, matches, exceptions, and engine settings."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .money import total

TIMING = "timing_difference"
FEE = "bank_fee_or_interest"
DUP = "duplicate_entry"
REVIEW = "needs_review"
CATEGORIES = (TIMING, FEE, DUP, REVIEW)

_CHECK_RE = re.compile(r"\bCHE?C?K\s*(?:NO\.?|#)?\s*(\d{3,8})\b", re.I)


@dataclass(frozen=True)
class Txn:
    id: str
    side: str  # "bank" or "book"
    date: date
    amount: Decimal
    payee: str
    memo: str = ""
    ref: str = ""

    def __post_init__(self):
        if not isinstance(self.amount, Decimal):
            raise TypeError(f"{self.id}: amount must be Decimal, got {type(self.amount).__name__}")

    @property
    def check_no(self) -> str:
        """Check number from the ref field, or from text like 'CHECK #1001' in the payee."""
        if self.ref.strip().isdigit():
            return self.ref.strip().lstrip("0")
        m = _CHECK_RE.search(f"{self.payee} {self.memo}")
        return m.group(1).lstrip("0") if m else ""


@dataclass
class Match:
    kind: str  # exact | fuzzy | one-to-many | many-to-one
    bank: tuple[Txn, ...]
    book: tuple[Txn, ...]
    confidence: float
    reason: str

    @property
    def residual(self) -> Decimal:
        """Book total minus bank total. Non-zero means a fee was netted or charged."""
        return total(self.book) - total(self.bank)


@dataclass
class Exception_:
    txn: Txn
    category: str
    reason: str


@dataclass
class Config:
    exact_days: int = 3
    fuzzy_days: int = 10
    fee_pct: Decimal = Decimal("0.035")
    fee_fixed: Decimal = Decimal("0.50")
    min_sim: float = 0.5
    group_min_sim: float = 0.3
    group_days_before: int = 6
    group_days_after: int = 2
    group_max_size: int = 6
    group_max_candidates: int = 16
    group_time_budget: float = 0.25
    timing_days: int = 5
    dup_days: int = 5
    assignment: str = "hungarian"  # or "greedy"
    period_end: date | None = None

    def fee_tol_cents(self, cents: int) -> int:
        return int(abs(cents) * self.fee_pct) + int(self.fee_fixed * 100)


@dataclass
class Result:
    matches: list[Match]
    exceptions: list[Exception_]
    bank: list[Txn]
    book: list[Txn]
    period_end: date
    stats: dict = field(default_factory=dict)
