"""Matching passes: exact and fuzzy candidates, global assignment, subset-sum groups, exception triage."""

from __future__ import annotations

import re
from datetime import date, timedelta

from .assign import greedy_matching, max_weight_matching
from .models import DUP, FEE, REVIEW, TIMING, Config, Exception_, Match, Result, Txn
from .money import fmt, to_cents, total
from .normalize import similarity
from .subset import bounded_subset_sum

FEE_WORDS = re.compile(
    r"\b(FEES?|SERVICE\s+CHARGE|SVC\s+CHG|MAINTENANCE|OVERDRAFT|NSF|INTEREST|INT\s+(?:PAID|PMT|EARNED)|"
    r"DIVIDEND|WIRE\s+(?:TRANSFER\s+)?FEE|ATM\s+FEE)\b",
    re.I,
)


def _days(a: Txn, b: Txn) -> int:
    return abs((a.date - b.date).days)


def _days_txt(n: int) -> str:
    return "same day" if n == 0 else f"{n} day{'s' if n != 1 else ''} apart"


def _fee_ok(bank_c: int, book_c: int, cfg: Config) -> bool:
    """Amounts equal, or the bank side is short (deposit) / long (withdrawal) by at most a processor fee."""
    if (bank_c > 0) != (book_c > 0):
        return False
    gap = abs(book_c) - abs(bank_c) if book_c > 0 else abs(bank_c) - abs(book_c)
    return 0 <= gap <= cfg.fee_tol_cents(book_c)


def pair_candidates(bank: list[Txn], book: list[Txn], cfg: Config) -> dict[tuple[int, int], tuple]:
    """All plausible 1:1 pairs. Returns {(bank_i, book_j): (score, kind, reason)}."""
    out = {}
    bc = [to_cents(t.amount) for t in bank]
    lc = [to_cents(t.amount) for t in book]
    for i, b in enumerate(bank):
        for j, lt in enumerate(book):
            days = _days(b, lt)
            if days > cfg.fuzzy_days or not _fee_ok(bc[i], lc[j], cfg):
                continue
            chk_b, chk_l = b.check_no, lt.check_no
            if chk_b and chk_l and chk_b != chk_l:
                continue
            check_hit = bool(chk_b and chk_b == chk_l)
            sim = 1.0 if check_hit else similarity(b.payee, lt.payee)
            diff = abs(bc[i] - lc[j])
            if diff == 0 and days <= cfg.exact_days:
                kind = "exact"
            elif check_hit or sim >= cfg.min_sim:
                kind = "fuzzy"
            else:
                continue
            s_amt = 1.0 if diff == 0 else 0.6 - 0.3 * diff / max(cfg.fee_tol_cents(lc[j]), 1)
            s_day = 1 - days / (cfg.fuzzy_days + 1)
            score = round(0.40 * s_amt + 0.25 * s_day + 0.35 * sim, 4)
            parts = ["amount equal" if diff == 0 else
                     f"amount within fee tolerance (bank {fmt(b.amount)} vs book {fmt(lt.amount)}, "
                     f"diff {fmt(abs(b.amount - lt.amount))})", _days_txt(days)]
            if check_hit:
                parts.append(f"check #{chk_b} on both sides")
            else:
                parts.append(f"payee '{b.payee}' ~ '{lt.payee}' (sim {sim:.2f})")
            out[(i, j)] = (score, kind, ", ".join(parts))
    return out


def _group_reason(a: Txn, chosen: tuple[Txn, ...], one_bank: bool, resid) -> tuple[str, str, float]:
    sims = [similarity(a.payee, t.payee) for t in chosen]
    if len(chosen) == 1:
        t = chosen[0]
        why = (f"amount within fee tolerance (bank {fmt(a.amount)} vs book {fmt(t.amount)}, diff "
               f"{fmt(abs(resid))}, {abs(resid) / abs(t.amount):.1%}), {_days_txt(_days(a, t))}, "
               f"payee '{a.payee}' ~ '{t.payee}' (sim {sims[0]:.2f})")
        conf = 0.40 * 0.6 + 0.25 * (1 - _days(a, t) / 11) + 0.35 * sims[0]
        return "fuzzy", why, round(conf, 3)
    span = f"{min(t.date for t in chosen)}..{max(t.date for t in chosen)}"
    many = "book entries" if one_bank else "bank items"
    one = f"bank {'deposit' if a.amount > 0 else 'withdrawal'}" if one_bank else "book entry"
    why = f"{len(chosen)} {many} sum to {fmt(abs(total(chosen)))}; {one} {fmt(abs(a.amount))}"
    if resid:
        gross = abs(total(chosen)) if one_bank else abs(a.amount)
        why += f" is {fmt(abs(resid))} less (likely processor fee, {abs(resid) / gross:.1%})"
    else:
        why += " exactly"
    why += f"; dates {span} vs {a.date}; payee '{a.payee}' ~ '{chosen[0].payee}' (sim {max(sims):.2f})"
    spread = (max(t.date for t in chosen) - min(t.date for t in chosen)).days
    conf = (0.93 if resid == 0 else 0.85) - 0.01 * len(chosen) - 0.01 * spread
    conf *= 0.8 + 0.2 * sum(sims) / len(sims)
    return ("one-to-many" if one_bank else "many-to-one"), why, round(max(0.3, min(0.97, conf)), 3)


def _group_pass(anchor_side: list[Txn], other_side: list[Txn], used: set[tuple[str, str]], cfg: Config,
                one_bank: bool, stats: dict, min_size: int = 2, beam: int = 64, keep: int = 24) -> list[Match]:
    """Match free anchors to subsets of free items on the other side, resolved jointly.

    Each anchor gets up to `keep` subset-sum solutions. A beam search over anchors in date order then
    picks one solution (or none) per anchor so no item is used twice, maximizing transactions covered
    and breaking ties by smaller fee residual and closer dates. Joint choice matters: two deposits on
    the same day can each "fit" the other's sales, and only the combined picture shows which is right.
    With min_size=1, a single fee-netted item competes with multi-item batches on equal terms.
    """
    options: list[tuple[Txn, list[tuple[float, tuple[Txn, ...]]]]] = []
    for a in sorted(anchor_side, key=lambda t: (t.date, t.id)):
        if (a.side, a.id) in used:
            continue
        if one_bank:  # one bank deposit/withdrawal covers book entries dated before it
            lo_d, hi_d = a.date - timedelta(cfg.group_days_before), a.date + timedelta(cfg.group_days_after)
        else:  # several bank charges posted around one book entry
            lo_d, hi_d = a.date - timedelta(cfg.group_days_before + 1), a.date + timedelta(cfg.group_days_before)
        cands = [t for t in other_side if (t.side, t.id) not in used and (t.amount > 0) == (a.amount > 0)
                 and lo_d <= t.date <= hi_d and abs(t.amount) <= abs(a.amount) * 2
                 and similarity(a.payee, t.payee) >= cfg.group_min_sim]
        if len(cands) < min_size:
            continue
        cands.sort(key=lambda t: (abs((t.date - a.date).days), t.id))
        cands = sorted(cands[: cfg.group_max_candidates], key=lambda t: (t.date, t.id))
        target = abs(to_cents(a.amount))
        # Fee slack only where a processor nets fees out of a deposit (bank side smaller than book).
        slack = cfg.fee_tol_cents(target) if one_bank and a.amount > 0 else 0
        res = bounded_subset_sum(
            [abs(to_cents(t.amount)) for t in cands], target, target + slack, min_size=min_size,
            max_size=cfg.group_max_size, max_candidates=cfg.group_max_candidates,
            time_budget=cfg.group_time_budget, max_solutions=256,
        )
        stats["subset_searches"] = stats.get("subset_searches", 0) + 1
        stats["subset_incomplete"] = stats.get("subset_incomplete", 0) + (not res.complete)
        sols = []
        for idx in res.solutions:
            chosen = tuple(cands[k] for k in idx)
            r = (sum(abs(to_cents(t.amount)) for t in chosen) - target) / max(target, 1)
            mean_days = sum(abs((t.date - a.date).days) for t in chosen) / len(chosen)
            sols.append((1 + len(chosen) - 4 * r - 0.03 * mean_days, chosen))
        if sols:
            options.append((a, sorted(sols, key=lambda s: -s[0])[:keep]))

    states: list[tuple[float, frozenset, tuple]] = [(0.0, frozenset(), ())]
    for a, sols in options:
        nxt = []
        for val, taken, picks in states:
            nxt.append((val, taken, picks))
            for gain, chosen in sols:
                ids = {t.id for t in chosen}
                if ids.isdisjoint(taken):
                    nxt.append((val + gain, taken | ids, (*picks, (a, chosen))))
        nxt.sort(key=lambda s: -s[0])
        states = nxt[:beam]
    matches = []
    for a, chosen in states[0][2]:
        used.update((t.side, t.id) for t in chosen)
        used.add((a.side, a.id))
        bank_t, book_t = ((a,), chosen) if one_bank else (chosen, (a,))
        kind, why, conf = _group_reason(a, chosen, one_bank, total(book_t) - total(bank_t))
        matches.append(Match(kind, bank_t, book_t, conf, why))
    return matches


def triage(bank_left: list[Txn], book_left: list[Txn], book_all: list[Txn], matched_ids: set[tuple[str, str]],
           period_end: date, cfg: Config) -> list[Exception_]:
    out = []
    for t in bank_left:
        text = f"{t.payee} {t.memo}"
        if FEE_WORDS.search(text):
            kind = "interest" if t.amount > 0 else "bank fee"
            out.append(Exception_(t, FEE, f"likely {kind}: bank-only item, text '{t.payee}' names a fee or "
                                          "interest; record it in the books"))
        else:
            what = "deposit" if t.amount > 0 else "withdrawal"
            out.append(Exception_(t, REVIEW, f"bank-only {what} with no book entry within {cfg.fuzzy_days} days "
                                             "and no fee/interest wording"))
    left_ids = {t.id for t in book_left}
    for t in sorted(book_left, key=lambda x: (x.date, x.id)):
        twin = next((m for m in book_all if m.id != t.id and m.amount == t.amount
                     and abs((m.date - t.date).days) <= cfg.dup_days
                     and similarity(m.payee, t.payee) >= 0.6
                     and ((m.side, m.id) in matched_ids
                          or (m.id in left_ids and (m.date, m.id) < (t.date, t.id)))), None)
        if twin:
            out.append(Exception_(t, DUP, f"likely duplicate of book entry {twin.id} ({twin.date}, same amount, "
                                          f"payee '{twin.payee}'); reverse one copy"))
        elif t.date > period_end - timedelta(cfg.timing_days) or (t.amount < 0 and t.check_no):
            if t.amount < 0:
                label = f"outstanding check #{t.check_no}" if t.check_no else "outstanding payment"
            else:
                label = "deposit in transit"
            out.append(Exception_(t, TIMING, f"likely timing difference: {label}, booked {t.date}, not yet on the "
                                             f"statement ending {period_end}"))
        else:
            out.append(Exception_(t, REVIEW, f"book-only entry dated {t.date}, mid-period, no bank item within "
                                             "tolerance; check amount and payee for a keying error"))
    _hint_transpositions(out, cfg)
    return out


def _hint_transpositions(exceptions: list[Exception_], cfg: Config) -> None:
    """Point review items at a likely keying error on the other side (difference divisible by 9)."""
    review = [e for e in exceptions if e.category == REVIEW]
    for e in review:
        if e.txn.side != "book":
            continue
        for o in review:
            t, b = e.txn, o.txn
            diff = abs(to_cents(t.amount) - to_cents(b.amount))
            if (b.side == "bank" and (t.amount > 0) == (b.amount > 0) and diff and diff % 9 == 0
                    and _days(t, b) <= cfg.fuzzy_days and similarity(t.payee, b.payee) >= cfg.min_sim):
                hint = f"; possible transposed digits vs {{}} {{}} ({fmt(t.amount)} booked, {fmt(b.amount)} at bank)"
                e.reason += hint.format("bank", b.id)
                o.reason += hint.format("book", t.id)
                break


def reconcile(bank: list[Txn], book: list[Txn], cfg: Config | None = None, period_end: date | None = None) -> Result:
    cfg = cfg or Config()
    period_end = cfg.period_end or period_end or max((t.date for t in bank), default=date.today())
    stats: dict = {}
    assign = greedy_matching if cfg.assignment == "greedy" else max_weight_matching
    cands = pair_candidates(bank, book, cfg)
    stats["candidates_1to1"] = len(cands)
    stats["assignment_weight"] = 0.0
    matches: list[Match] = []
    used: set[tuple[str, str]] = set()

    def assign_stage(keep) -> None:
        weights = {k: v[0] for k, v in cands.items() if keep(k)
                   and ("bank", bank[k[0]].id) not in used and ("book", book[k[1]].id) not in used}
        pairs = assign(weights)
        stats["assignment_weight"] = round(stats["assignment_weight"] + sum(weights[p] for p in pairs), 4)
        for i, j in pairs:
            score, kind, why = cands[(i, j)]
            matches.append(Match(kind, (bank[i],), (book[j],), score, why))
            used.update({("bank", bank[i].id), ("book", book[j].id)})

    # Stage 1: equal amounts (exact window, or fuzzy on payee/check number with a wider date window).
    assign_stage(lambda k: bank[k[0]].amount == book[k[1]].amount)
    # Stage 2: one bank item covers 1..n book entries, fees netted (batched card deposits, split payments).
    matches += _group_pass(bank, book, used, cfg, one_bank=True, stats=stats, min_size=1)
    # Stage 3: several bank items booked as one entry (exact sums).
    matches += _group_pass(book, bank, used, cfg, one_bank=False, stats=stats)
    # Stage 4: remaining fee-tolerance 1:1 pairs.
    assign_stage(lambda k: True)
    bank_left = [t for t in bank if (t.side, t.id) not in used]
    book_left = [t for t in book if (t.side, t.id) not in used]
    exceptions = triage(bank_left, book_left, book, used, period_end, cfg)
    matches.sort(key=lambda m: (m.bank[0].date, m.bank[0].id))
    return Result(matches, exceptions, bank, book, period_end, stats)
