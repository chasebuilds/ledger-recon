"""Synthetic month of small-business banking with known ground truth.

Everything here is invented: vendor names, clients, amounts. The point is to score the engine against
answers we already know, not to imitate any real company's books.
"""

from __future__ import annotations

import csv
import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from .models import DUP, FEE, REVIEW, TIMING, Txn
from .money import from_cents, total
from .ofx import write_ofx

VENDORS = [  # bank descriptor, book payee, min dollars, max dollars
    ("SQ *JOES COFFEE {n}", "Joe's Coffee", 8, 60),
    ("PAYPAL *ADOBE INC", "Adobe", 20, 90),
    ("POS DEBIT HOME DEPOT #{n}", "Home Depot", 30, 450),
    ("TST* CORNER BAKERY {n}", "Corner Bakery", 15, 120),
    ("COMCAST CABLE {n}", "Comcast", 80, 220),
    ("CITY WATER UTIL {n}", "City Water Utility", 40, 160),
    ("STAPLES {n}", "Staples", 12, 300),
    ("SHELL OIL {n}", "Shell", 25, 90),
    ("GOOGLE *GSUITE", "Google Workspace", 12, 60),
    ("FEDEX {n}", "FedEx", 10, 140),
    ("CHECKCARD OFFICE DEPOT {n}", "Office Depot", 15, 250),
    ("ACH DEBIT PGE UTILITY", "PGE Utility", 90, 400),
]
CLIENTS = ["Acme Corp", "Birch Studio", "Delta Design", "Northwind Traders", "Lumen Labs", "Riverside Clinic"]
CONTRACTORS = ["Rivera Plumbing", "Park Electric", "Greenway Landscaping", "Summit Cleaning"]


@dataclass
class Scenario:
    bank: list[Txn]
    book: list[Txn]
    groups: dict[str, tuple[set[str], set[str]]]  # truth match groups: gid -> (bank ids, book ids)
    categories: dict[tuple[str, str], str]  # (side, id) -> truth exception category
    dup_of: dict[str, str]  # duplicate book id -> original book id
    opening: Decimal
    start: date
    end: date
    meta: dict = field(default_factory=dict)


def _typo(rng: random.Random, s: str) -> str:
    words = s.split()
    k = max(range(len(words)), key=lambda i: len(words[i]))
    w = words[k]
    if len(w) < 4:
        return s
    i = rng.randrange(1, len(w) - 2)
    op = rng.choice(["swap", "drop", "double"])
    w = {"swap": w[:i] + w[i + 1] + w[i] + w[i + 2:], "drop": w[:i] + w[i + 1:], "double": w[:i] + w[i] + w[i:]}[op]
    words[k] = w
    return " ".join(words)


def generate(seed: int = 7, year: int = 2026, month: int = 3, transposition: bool = True,
             hard: bool = False) -> Scenario:
    """hard=True adds same-amount recurring charges with irregular posting lags (assignment stress)."""
    rng = random.Random(seed)
    start = date(year, month, 1)
    end = (date(year + month // 12, month % 12 + 1, 1)) - timedelta(1)
    ndays = end.day
    day = lambda d: start + timedelta(d - 1)  # noqa: E731
    raw: list[dict] = []  # each: side, date, cents, payee, memo, ref, gid | cat
    gid_n = iter(range(1, 10_000))
    store = lambda: str(rng.randint(100, 9999))  # noqa: E731

    def add(side, d, cents, payee, memo="", ref="", gid=None, cat=None, tag=None):
        raw.append(dict(side=side, date=d, cents=cents, payee=payee, memo=memo, ref=ref, gid=gid, cat=cat, tag=tag))
        return raw[-1]

    def book_payee(p):
        return _typo(rng, p) if rng.random() < 0.25 else p

    # Vendor card purchases and ACH bills: 1:1, bank posts 0-3 days later, some payee typos in the books.
    vendor_items = []
    for _ in range(rng.randint(18, 26)):
        desc, payee, lo, hi = rng.choice(VENDORS)
        lag = rng.randint(0, 3)
        d = day(rng.randint(1, ndays - lag))
        cents = -rng.randint(lo * 100, hi * 100)
        g = f"g{next(gid_n)}"
        add("bank", d + timedelta(lag), cents, desc.format(n=store()), gid=g)
        vendor_items.append(add("book", d, cents, book_payee(payee), memo="card purchase", gid=g))

    # Rent and contractor checks clear 2-8 days after they are written.
    check_no = 1001
    for payee, amt, dd in [("Harbor Property Mgmt", rng.choice([2400, 2650, 3100]) * 100, 1)] + [
        (rng.choice(CONTRACTORS), rng.randint(150, 1800) * 100, rng.randint(3, 18)) for _ in range(rng.randint(1, 3))
    ]:
        g = f"g{next(gid_n)}"
        d = day(dd)
        add("book", d, -amt, payee, memo="check", ref=str(check_no), gid=g)
        add("bank", d + timedelta(rng.randint(2, 8)), -amt, f"CHECK {check_no}", ref=str(check_no), gid=g)
        check_no += 1

    # Payroll twice a month.
    for dd in (13, min(27, ndays)):
        g = f"g{next(gid_n)}"
        cents = -rng.randint(3000_00, 6500_00)
        add("bank", day(dd), cents, f"GUSTO PAYROLL {store()} PPD", gid=g)
        add("book", day(dd), cents, "Gusto Payroll", gid=g)

    # Client invoice payments: mostly 1:1, one split deposit paying 2-3 invoices, maybe one via PayPal net of fee.
    inv = 1040
    clients = rng.sample(CLIENTS[:4], 4)
    for c in clients[:3]:
        g = f"g{next(gid_n)}"
        d = day(rng.randint(2, ndays - 6))
        cents = rng.randint(400_00, 4500_00)
        add("book", d, cents, book_payee(c), memo=f"Inv {inv}", gid=g)
        desc = f"{c.upper()} ACH DEPOSIT" if rng.random() < 0.8 else f"MOBILE DEPOSIT {store()}"
        add("bank", d + timedelta(rng.randint(0, 2)), cents, desc, gid=g)
        inv += 1
    c = clients[3]
    g = f"g{next(gid_n)}"
    d = day(rng.randint(3, ndays - 7))
    parts = [rng.randint(300_00, 2500_00) for _ in range(rng.randint(2, 3))]
    for p in parts:
        add("book", d, p, book_payee(c), memo=f"Inv {inv}", gid=g)
        inv += 1
    add("bank", d + timedelta(rng.randint(0, 1)), sum(parts), f"DEPOSIT {c.upper()}", gid=g)
    if rng.random() < 0.6:
        c = rng.choice(CLIENTS[:4])
        g = f"g{next(gid_n)}"
        d = day(rng.randint(2, ndays - 6))
        gross = rng.randint(200_00, 1500_00)
        add("book", d, gross, c, memo=f"Inv {inv} via PayPal", gid=g)
        net = gross - (gross * 349 // 10000 + 49)
        add("bank", d + timedelta(rng.randint(0, 2)), net, f"PAYPAL *{c.upper()}", gid=g)
        inv += 1

    # Card sales: one book entry per trading day; processor batches 1-3 days and deposits net of fees.
    sale_days = [dd for dd in range(1, ndays - 3) if rng.random() < 0.7]
    k = 0
    while k < len(sale_days):
        batch = [dd for dd in sale_days[k : k + rng.randint(1, 3)] if dd - sale_days[k] <= 3]
        k += len(batch)
        dep = batch[-1] + rng.randint(1, 2)
        if dep > ndays:
            break
        g = f"g{next(gid_n)}"
        gross = [rng.randint(150_00, 900_00) for _ in batch]
        for dd, cents in zip(batch, gross, strict=True):
            add("book", day(dd), cents, "Square card sales", memo="daily card sales", gid=g)
        fee = (sum(gross) * 26 + 500) // 1000 + 10 * len(batch)
        add("bank", day(dep), sum(gross) - fee, f"SQUARE INC DEPOSIT {store()}", gid=g)

    # Several Amazon charges booked as one bill.
    for _ in range(rng.randint(1, 2)):
        g = f"g{next(gid_n)}"
        d0 = rng.randint(2, ndays - 5)
        charges = [-rng.randint(9_00, 180_00) for _ in range(rng.randint(2, 4))]
        for c_ in charges:
            add("bank", day(d0 + rng.randint(0, 2)), c_, f"AMZN MKTP US*{rng.randint(10**5, 10**6 - 1)}", gid=g)
        add("book", day(d0 + 2), sum(charges), "Amazon", memo=f"office supplies ({len(charges)} orders)", gid=g)

    if hard:  # identical weekly charges whose bank posting lag varies 0-6 days: only dates tell them apart
        amt = -rng.choice([49_00, 75_00, 99_00])
        for wk in range(rng.randint(4, 5)):
            g = f"g{next(gid_n)}"
            d = day(1 + wk * 6 + rng.randint(0, 2))
            add("book", d, amt, "Facebook Ads", gid=g)
            add("bank", d + timedelta(rng.choice([0, 1, 5, 6])), amt, f"FACEBK ADS {store()}", gid=g)

    # Bank-only fees and interest.
    add("bank", end, -rng.choice([12_00, 15_00]), "MONTHLY SERVICE FEE", cat=FEE)
    add("bank", end, rng.randint(50, 400), "INTEREST PAYMENT", cat=FEE)
    if rng.random() < 0.4:
        add("bank", day(rng.randint(5, 25)), -25_00, "WIRE TRANSFER FEE", cat=FEE)

    # Timing: checks written late in the month (and sometimes an older one) that have not cleared,
    # plus a deposit recorded on the last day that the bank has not credited yet.
    late = [rng.randint(ndays - 4, ndays) for _ in range(rng.randint(1, 2))]
    if rng.random() < 0.5:
        late.append(rng.randint(8, 18))
    for dd in late:
        add("book", day(dd), -rng.randint(120_00, 1600_00), rng.choice(CONTRACTORS), memo="check",
            ref=str(check_no), cat=TIMING)
        check_no += 1
    add("book", day(rng.randint(ndays - 1, ndays)), rng.randint(300_00, 2500_00), CLIENTS[4], memo=f"Inv {inv}",
        cat=TIMING)

    # Duplicate: one vendor bill keyed twice.
    orig = rng.choice(vendor_items)
    dup = add("book", orig["date"] + timedelta(rng.randint(0, 1)), orig["cents"], orig["payee"], orig["memo"],
              cat=DUP, tag="dup")
    dup["dup_of"] = orig

    # Transposition: the books record 54.20 as 45.20. Both sides land in needs_review.
    if transposition:
        dd = rng.randint(3, 18)
        while True:
            dollars = rng.randint(12, 98)
            if dollars // 10 != dollars % 10 and dollars % 10:
                break
        cents_part = rng.randint(0, 99)
        swapped = (dollars % 10) * 10 + dollars // 10
        add("bank", day(dd + 1), -(dollars * 100 + cents_part), "SQ *JOES COFFEE " + store(), cat=REVIEW)
        add("book", day(dd), -(swapped * 100 + cents_part), "Joe's Coffee", memo="card purchase", cat=REVIEW)

    # Assign ids in date order so ids carry no hint of the truth.
    bank, book, groups, cats, dup_of, by_obj = [], [], {}, {}, {}, {}
    for side, out, prefix in (("bank", bank, "B"), ("book", book, "L")):
        rows = sorted((r for r in raw if r["side"] == side), key=lambda r: (r["date"], r["payee"], r["cents"]))
        for n, r in enumerate(rows, 1):
            t = Txn(f"{prefix}{n:04d}", side, r["date"], from_cents(r["cents"]), r["payee"], r["memo"], r["ref"])
            out.append(t)
            by_obj[id(r)] = t
            if r["gid"]:
                groups.setdefault(r["gid"], (set(), set()))[0 if side == "bank" else 1].add(t.id)
            else:
                cats[(side, t.id)] = r["cat"]
    for r in raw:
        if r.get("dup_of"):
            dup_of[by_obj[id(r)].id] = by_obj[id(r["dup_of"])].id
    opening = from_cents(rng.randint(8000_00, 20000_00))
    return Scenario(bank, book, groups, cats, dup_of, opening, start, end, {"seed": seed})


def write_files(sc: Scenario, outdir: str | Path) -> dict[str, Path]:
    """Write bank.csv (with running balance), bank.ofx, ledger.csv (QuickBooks register), map.yml."""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    paths = {k: outdir / n for k, n in [("bank", "bank.csv"), ("ofx", "bank.ofx"), ("ledger", "ledger.csv"),
                                         ("map", "map.yml")]}
    with open(paths["bank"], "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Posted Date", "Description", "Amount", "Check Number", "Balance"])
        bal = sc.opening
        for t in sc.bank:
            bal += t.amount
            w.writerow([t.date.strftime("%m/%d/%Y"), t.payee, f"{t.amount}", t.ref, f"{bal}"])
    with open(paths["ledger"], "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Date", "Ref No.", "Payee", "Memo", "Payment", "Deposit", "Balance"])
        bal = sc.opening
        for t in sc.book:
            bal += t.amount
            pay, dep = (f"{-t.amount:,}", "") if t.amount < 0 else ("", f"{t.amount:,}")
            w.writerow([t.date.strftime("%m/%d/%Y"), t.ref, t.payee, t.memo, pay, dep, f"{bal:,}"])
    paths["ofx"].write_text(write_ofx(sc.bank, sc.opening + total(sc.bank), sc.start, sc.end), encoding="utf-8")
    paths["map"].write_text(
        "# Column map for ledger-recon. Keys: date, amount | inflow/outflow, payee, memo, ref, id, balance.\n"
        "bank:\n  date: Posted Date\n  payee: Description\n  amount: Amount\n  ref: Check Number\n"
        "  balance: Balance\n  date_format: \"%m/%d/%Y\"\n"
        "ledger:\n  preset: quickbooks\n  date_format: \"%m/%d/%Y\"\n"
        f"period_end: {sc.end.isoformat()}\n",
        encoding="utf-8",
    )
    return paths
