"""Payee normalization and token similarity."""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from functools import lru_cache

_PREFIX = re.compile(
    r"^\s*(?:SQ\s*\*|TST\s*\*|PAYPAL\s*\*|PP\s*\*|SP\s*\*|IN\s*\*|"
    r"POS\s+(?:DEBIT|PURCHASE|PURCH|WITHDRAWAL)|DEBIT\s+CARD\s+PURCHASE|VISA\s+PURCHASE|"
    r"CHECK\s*CARD|CHECKCARD|PURCHASE\s+AUTHORIZED\s+ON\s+\d\d/\d\d|"
    r"ACH\s+(?:DEBIT|CREDIT|DEPOSIT|DEP)|ONLINE\s+(?:PAYMENT|TRANSFER)|RECURRING\s+PAYMENT|DDA\s+DEBIT)\s*",
    re.I,
)
STOP = {
    "inc", "llc", "ltd", "co", "corp", "the", "and", "of", "deposit", "payment", "pmt", "purchase",
    "ppd", "web", "ccd", "ach", "debit", "credit", "pos", "mktp", "us", "com", "www", "online", "ref",
}
ALIASES = {"amzn": "amazon", "wm": "walmart", "wal": "walmart", "svc": "service", "chg": "charge", "util": "utility"}
STATES = set(
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND "
    "OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".lower().split()
)


@lru_cache(maxsize=4096)
def normalize(payee: str) -> tuple[str, ...]:
    """'SQ *JOES COFFEE 0423' -> ('joes', 'coffee'). Strips processor prefixes, store numbers, noise."""
    s = payee or ""
    for _ in range(3):
        s2 = _PREFIX.sub("", s)
        if s2 == s:
            break
        s = s2
    s = s.replace("'", "").replace("’", "").lower()
    s = re.sub(r"#\s*\S+", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    toks = [ALIASES.get(t, t) for t in s.split() if not any(c.isdigit() for c in t)]
    if len(toks) > 1 and toks[-1] in STATES:
        toks = toks[:-1]
    out = [t for t in toks if t not in STOP and len(t) > 1]
    return tuple(dict.fromkeys(out))


def _tok_ratio(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if len(a) >= 3 and len(b) >= 3 and (a.startswith(b) or b.startswith(a)):
        return 0.9
    return SequenceMatcher(None, a, b).ratio()


@lru_cache(maxsize=65536)
def similarity(a: str, b: str) -> float:
    """Blend of soft Dice and soft overlap over normalized tokens (0..1)."""
    ta, tb = normalize(a), normalize(b)
    if not ta or not tb:
        return 0.0
    small, big = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    hits = 0.0
    for t in small:
        best = max(_tok_ratio(t, u) for u in big)
        if best >= 0.8:
            hits += best
    dice = 2 * hits / (len(ta) + len(tb))
    overlap = hits / len(small)
    joined = SequenceMatcher(None, "".join(ta), "".join(tb)).ratio()
    return round(max(0.5 * dice + 0.5 * overlap, joined if joined >= 0.85 else 0.0), 3)
