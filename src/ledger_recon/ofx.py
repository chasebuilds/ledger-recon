"""Minimal OFX/QFX parser for both SGML (v1, unclosed leaf tags) and XML (v2) statements."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .models import Txn
from .money import parse_amount

_TAG = re.compile(r"<(/?)([A-Za-z0-9._]+)\s*>([^<]*)")


@dataclass
class Node:
    name: str
    text: str = ""
    children: list[Node] = field(default_factory=list)

    def walk(self):
        for c in self.children:
            yield c
            yield from c.walk()

    def find(self, name: str) -> Node | None:
        return next((n for n in self.walk() if n.name == name), None)

    def findall(self, name: str) -> list[Node]:
        return [n for n in self.walk() if n.name == name]

    def get(self, name: str, default: str = "") -> str:
        n = self.find(name)
        return n.text if n and n.text else default


@dataclass
class OfxStatement:
    transactions: list[Txn]
    ledger_balance: Decimal | None
    balance_date: date | None
    start: date | None
    end: date | None
    account: str


def parse_tree(text: str) -> Node:
    i = text.upper().find("<OFX>")
    if i < 0:
        raise ValueError("no <OFX> element found")
    body = re.sub(r"<!--.*?-->|<\?.*?\?>", "", text[i:], flags=re.S)
    root = Node("ROOT")
    stack = [root]
    for close, name, raw in _TAG.findall(body):
        name = name.upper()
        if close:
            # Pop to the matching aggregate. A close tag for an XML leaf matches nothing open: ignore it.
            for k in range(len(stack) - 1, 0, -1):
                if stack[k].name == name:
                    del stack[k:]
                    break
            continue
        node = Node(name, html.unescape(raw.strip()))
        stack[-1].children.append(node)
        if not node.text:
            stack.append(node)
    return root


def ofx_date(s: str) -> date | None:
    s = s.strip()
    if len(s) < 8 or not s[:8].isdigit():
        return None
    return date(int(s[:4]), int(s[4:6]), int(s[6:8]))


def parse_ofx(text: str) -> OfxStatement:
    root = parse_tree(text)
    txns = []
    for k, n in enumerate(root.findall("STMTTRN"), 1):
        d = ofx_date(n.get("DTPOSTED")) or ofx_date(n.get("DTUSER"))
        if d is None:
            raise ValueError(f"STMTTRN #{k} has no DTPOSTED")
        payee = n.get("NAME") or n.get("PAYEE") or n.get("MEMO") or n.get("TRNTYPE")
        txns.append(Txn(
            id=n.get("FITID") or f"B{k:04d}", side="bank", date=d, amount=parse_amount(n.get("TRNAMT")),
            payee=payee, memo=n.get("MEMO"), ref=n.get("CHECKNUM") or "",
        ))
    bal = root.find("LEDGERBAL")
    tl = root.find("BANKTRANLIST")
    return OfxStatement(
        transactions=txns,
        ledger_balance=parse_amount(bal.get("BALAMT")) if bal and bal.get("BALAMT") else None,
        balance_date=ofx_date(bal.get("DTASOF")) if bal else None,
        start=ofx_date(tl.get("DTSTART")) if tl else None,
        end=ofx_date(tl.get("DTEND")) if tl else None,
        account=root.get("ACCTID"),
    )


def write_ofx(txns: list[Txn], ledger_balance: Decimal, start: date, end: date, account: str = "000123") -> str:
    """Write an OFX 1.02 SGML statement (used by the demo and tests)."""
    d = lambda x: x.strftime("%Y%m%d")  # noqa: E731
    rows = []
    for t in txns:
        kind = "CHECK" if t.check_no else ("CREDIT" if t.amount > 0 else "DEBIT")
        rows.append(
            f"<STMTTRN>\n<TRNTYPE>{kind}\n<DTPOSTED>{d(t.date)}120000\n<TRNAMT>{t.amount}\n<FITID>{t.id}\n"
            + (f"<CHECKNUM>{t.check_no}\n" if t.check_no else "")
            + f"<NAME>{html.escape(t.payee[:32], quote=False)}\n"
            + (f"<MEMO>{html.escape(t.memo, quote=False)}\n" if t.memo else "")
            + "</STMTTRN>"
        )
    return (
        "OFXHEADER:100\nDATA:OFXSGML\nVERSION:102\nSECURITY:NONE\nENCODING:USASCII\nCHARSET:1252\n"
        "COMPRESSION:NONE\nOLDFILEUID:NONE\nNEWFILEUID:NONE\n\n<OFX>\n<SIGNONMSGSRSV1><SONRS>"
        "<STATUS><CODE>0<SEVERITY>INFO</STATUS><DTSERVER>" + d(end) + "<LANGUAGE>ENG</SONRS></SIGNONMSGSRSV1>\n"
        "<BANKMSGSRSV1><STMTTRNRS><TRNUID>1<STATUS><CODE>0<SEVERITY>INFO</STATUS>\n<STMTRS><CURDEF>USD\n"
        f"<BANKACCTFROM><BANKID>000000000<ACCTID>{account}<ACCTTYPE>CHECKING</BANKACCTFROM>\n"
        f"<BANKTRANLIST>\n<DTSTART>{d(start)}\n<DTEND>{d(end)}\n" + "\n".join(rows) + "\n</BANKTRANLIST>\n"
        f"<LEDGERBAL><BALAMT>{ledger_balance}<DTASOF>{d(end)}</LEDGERBAL>\n"
        "</STMTRS></STMTTRNRS></BANKMSGSRSV1>\n</OFX>\n"
    )
