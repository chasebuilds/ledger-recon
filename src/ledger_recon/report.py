"""Write matches.csv, exceptions.csv, rec.txt and the HTML report."""

from __future__ import annotations

import csv
import json
from datetime import date
from importlib.resources import files
from pathlib import Path

from .models import Result
from .money import total
from .rec import RecStatement


def write_matches(res: Result, path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["match_id", "kind", "bank_ids", "book_ids", "bank_dates", "book_dates", "bank_amount",
                    "book_amount", "residual", "confidence", "reason"])
        for n, m in enumerate(res.matches, 1):
            w.writerow([f"M{n:04d}", m.kind, " ".join(t.id for t in m.bank), " ".join(t.id for t in m.book),
                        " ".join(str(t.date) for t in m.bank), " ".join(str(t.date) for t in m.book),
                        total(m.bank), total(m.book), m.residual, f"{m.confidence:.3f}", m.reason])


def write_exceptions(res: Result, path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["side", "id", "date", "amount", "payee", "memo", "category", "reason"])
        for e in sorted(res.exceptions, key=lambda e: (e.category, e.txn.side, e.txn.date, e.txn.id)):
            t = e.txn
            w.writerow([t.side, t.id, t.date, t.amount, t.payee, t.memo, e.category, e.reason])


def _line(ln) -> dict:
    return {"label": ln.label, "amount": str(ln.amount), "count": len(ln.items)}


def report_data(res: Result, rec: RecStatement, sources: dict[str, str]) -> dict:
    matched_bank = sum(len(m.bank) for m in res.matches)
    review = [e for e in res.exceptions if e.category == "needs_review"]
    return {
        "generated": date.today().isoformat(),
        "sources": sources,
        "summary": {
            "bank_count": len(res.bank), "book_count": len(res.book), "match_count": len(res.matches),
            "matched_bank": matched_bank,
            "matched_pct": round(100 * matched_bank / len(res.bank)) if res.bank else 0,
            "exception_count": len(res.exceptions), "review_count": len(review),
            "group_count": sum(1 for m in res.matches if len(m.bank) + len(m.book) > 2),
            "avg_conf": f"{sum(m.confidence for m in res.matches) / max(len(res.matches), 1):.2f}",
        },
        "rec": {
            "period_end": str(rec.period_end), "bank_balance": str(rec.bank_balance),
            "book_balance": str(rec.book_balance), "adjusted_bank": str(rec.adjusted_bank),
            "adjusted_book": str(rec.adjusted_book), "difference": str(rec.difference),
            "review_net": str(rec.review_net), "review_count": len(rec.review_bank) + len(rec.review_book),
            "ties": rec.ties, "explained": rec.explained,
            "bank_lines": [_line(ln) for ln in rec.bank_lines],
            "book_lines": [_line(ln) for ln in rec.book_lines],
        },
        "matches": [{
            "kind": m.kind, "bank_ids": [t.id for t in m.bank], "book_ids": [t.id for t in m.book],
            "bank_amount": str(total(m.bank)), "book_amount": str(total(m.book)),
            "confidence": f"{m.confidence:.2f}", "reason": m.reason,
        } for m in res.matches],
        "exceptions": [{
            "side": e.txn.side, "id": e.txn.id, "date": str(e.txn.date), "payee": e.txn.payee,
            "amount": str(e.txn.amount), "category": e.category, "reason": e.reason,
        } for e in res.exceptions],
    }


def write_html(res: Result, rec: RecStatement, path: Path, sources: dict[str, str]) -> None:
    tpl = files("ledger_recon").joinpath("report_template.html").read_text(encoding="utf-8")
    blob = json.dumps(report_data(res, rec, sources)).replace("</", "<\\/")
    path.write_text(tpl.replace("__DATA__", blob), encoding="utf-8")


def write_all(res: Result, rec: RecStatement, outdir: str | Path, sources: dict[str, str]) -> dict[str, Path]:
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    paths = {"matches": outdir / "matches.csv", "exceptions": outdir / "exceptions.csv",
             "rec": outdir / "rec.txt", "html": outdir / "report.html"}
    write_matches(res, paths["matches"])
    write_exceptions(res, paths["exceptions"])
    paths["rec"].write_text(rec.text() + "\n", encoding="utf-8")
    write_html(res, rec, paths["html"], sources)
    return paths
