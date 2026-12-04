"""Load bank statements (CSV or OFX/QFX) and ledgers (QuickBooks / Xero style CSV)."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import yaml

from .models import Txn
from .money import ZERO, parse_amount
from .ofx import parse_ofx

PRESETS: dict[str, dict[str, list[str]]] = {
    "quickbooks": {
        "date": ["Date"], "inflow": ["Deposit"], "outflow": ["Payment"], "payee": ["Payee", "Name"],
        "memo": ["Memo", "Memo/Description"], "ref": ["Ref No.", "Num", "No."], "balance": ["Balance"],
    },
    "xero": {
        "date": ["Date"], "amount": ["Amount"], "payee": ["Payee", "Contact"], "memo": ["Description"],
        "ref": ["Reference", "Cheque No."],
    },
    "generic": {
        "date": ["Date", "Posted Date", "Posting Date", "Transaction Date"], "amount": ["Amount"],
        "inflow": ["Credit", "Deposit"], "outflow": ["Debit", "Withdrawal"],
        "payee": ["Description", "Payee", "Name"], "memo": ["Memo", "Details"], "id": ["Id", "ID", "FITID"],
        "ref": ["Check Number", "Check No", "Check"], "balance": ["Balance", "Running Balance"],
    },
}
DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%Y%m%d", "%d %b %Y", "%b %d, %Y", "%Y/%m/%d")


@dataclass
class Loaded:
    txns: list[Txn]
    end_balance: Decimal | None
    start: date | None
    end: date | None
    source: str


def load_map(path: str | Path | None) -> dict:
    if not path:
        return {}
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError("map file must be a mapping with 'bank' and/or 'ledger' keys")
    return data


def parse_date(s: str, fmt: str | None = None) -> date:
    s = s.strip()
    for f in (fmt,) if fmt else DATE_FORMATS:
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognized date {s!r}; set date_format in the map file")


def _detect(headers: set[str]) -> str:
    low = {h.lower() for h in headers}
    if {"deposit", "payment"} <= low:
        return "quickbooks"
    if {"amount", "payee", "reference"} <= low:
        return "xero"
    return "generic"


def _resolve(headers: list[str], spec: dict) -> dict[str, str]:
    """Map logical fields to real header names (case-insensitive)."""
    low = {h.strip().lower(): h for h in headers}
    out = {}
    for key, names in spec.items():
        if key in {"preset", "date_format", "negate", "opening_balance"}:
            continue
        for name in [names] if isinstance(names, str) else names:
            if name.strip().lower() in low:
                out[key] = low[name.strip().lower()]
                break
    if "date" not in out or not ("amount" in out or "inflow" in out or "outflow" in out):
        raise ValueError(f"cannot find date/amount columns in {headers}; add a column map")
    return out


def load_csv(path: str | Path, side: str, spec: dict | None = None) -> Loaded:
    spec = dict(spec or {})
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
        headers = list(rows[0].keys()) if rows else []
    if not rows:
        return Loaded([], None, None, None, Path(path).name)
    preset = spec.get("preset") or _detect(set(headers))
    merged = {**PRESETS[preset], **{k: v for k, v in spec.items() if k != "preset"}}
    cols = _resolve(headers, merged)
    fmt, negate = spec.get("date_format"), bool(spec.get("negate"))
    prefix = "B" if side == "bank" else "L"
    txns, balances = [], []
    for i, r in enumerate(rows, 1):
        cell = lambda k, r=r: (r.get(cols[k]) or "").strip() if k in cols else ""  # noqa: E731
        if not cell("date"):
            continue
        if "amount" in cols and cell("amount"):
            amt = parse_amount(cell("amount"))
        else:
            amt = (parse_amount(cell("inflow")) if cell("inflow") else ZERO) - (
                abs(parse_amount(cell("outflow"))) if cell("outflow") else ZERO
            )
        if negate:
            amt = -amt
        txns.append(Txn(
            id=cell("id") or f"{prefix}{i:04d}", side=side, date=parse_date(cell("date"), fmt), amount=amt,
            payee=cell("payee"), memo=cell("memo"), ref=cell("ref"),
        ))
        if cell("balance"):
            balances.append(parse_amount(cell("balance")))
    end_bal = None
    if len(balances) == len(txns) and txns:
        # Files come newest-first or oldest-first; the ending balance sits on the latest end.
        end_bal = balances[0] if txns[0].date > txns[-1].date else balances[-1]
    dates = [t.date for t in txns]
    return Loaded(txns, end_bal, min(dates), max(dates), Path(path).name)


def load_bank(path: str | Path, spec: dict | None = None) -> Loaded:
    if Path(path).suffix.lower() in {".ofx", ".qfx"}:
        st = parse_ofx(Path(path).read_text(encoding="utf-8", errors="replace"))
        dates = [t.date for t in st.transactions]
        return Loaded(st.transactions, st.ledger_balance, st.start or min(dates, default=None),
                      st.end or max(dates, default=None), Path(path).name)
    return load_csv(path, "bank", spec)


def load_ledger(path: str | Path, spec: dict | None = None) -> Loaded:
    return load_csv(path, "book", spec)
