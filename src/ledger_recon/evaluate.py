"""Score the engine against generator ground truth over many seeds."""

from __future__ import annotations

from dataclasses import dataclass

from .engine import reconcile
from .generator import Scenario, generate
from .models import CATEGORIES, Config, Result
from .money import total
from .rec import build_rec


@dataclass
class Score:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    def add(self, other: Score):
        self.tp, self.fp, self.fn = self.tp + other.tp, self.fp + other.fp, self.fn + other.fn

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 1.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 1.0


def _pairs_truth(sc: Scenario) -> set[tuple[str, str]]:
    return {(b, lt) for bs, ls in sc.groups.values() for b in bs for lt in ls}


def score_result(sc: Scenario, res: Result) -> dict:
    """Pair-level match precision/recall and per-category exception precision/recall.

    A duplicate pair is symmetric: if the engine matched the copy and flagged the original, the two
    ids are swapped before scoring, since either reading is correct.
    """
    swap = {}
    flagged = {e.txn.id for e in res.exceptions if e.txn.side == "book" and e.category == "duplicate_entry"}
    for copy, orig in sc.dup_of.items():
        if orig in flagged:
            swap[orig], swap[copy] = copy, orig
    s = lambda i: swap.get(i, i)  # noqa: E731
    pred = {(b.id, s(lt.id)) for m in res.matches for b in m.bank for lt in m.book}
    truth = _pairs_truth(sc)
    pairs = Score(len(pred & truth), len(pred - truth), len(truth - pred))
    gtruth = {(frozenset(bs), frozenset(ls)) for bs, ls in sc.groups.values()}
    gpred = {(frozenset(t.id for t in m.bank), frozenset(s(t.id) for t in m.book)) for m in res.matches}
    groups = Score(len(gpred & gtruth), len(gpred - gtruth), len(gtruth - gpred))

    true_lab = {}
    for t in sc.bank + sc.book:
        true_lab[(t.side, t.id)] = sc.categories.get((t.side, t.id), "matched")
    pred_lab = {k: "matched" for k in true_lab}
    for e in res.exceptions:
        pred_lab[(e.txn.side, s(e.txn.id) if e.txn.side == "book" else e.txn.id)] = e.category
    cats = {c: Score() for c in CATEGORIES}
    for k, tl in true_lab.items():
        pl = pred_lab[k]
        for c in CATEGORIES:
            cats[c].add(Score(int(tl == c and pl == c), int(tl != c and pl == c), int(tl == c and pl != c)))
    return {"pairs": pairs, "groups": groups, "cats": cats}


def run_eval(seeds: range = range(1, 21), assignment: str = "hungarian", hard: bool = False) -> dict:
    agg = {"pairs": Score(), "groups": Score(), "cats": {c: Score() for c in CATEGORIES}}
    ties = explained = 0
    weight = 0.0
    for seed in seeds:
        sc = generate(seed, hard=hard)
        res = reconcile(sc.bank, sc.book, Config(assignment=assignment, period_end=sc.end))
        r = score_result(sc, res)
        agg["pairs"].add(r["pairs"])
        agg["groups"].add(r["groups"])
        for c in CATEGORIES:
            agg["cats"][c].add(r["cats"][c])
        rec = build_rec(res, sc.opening + total(sc.bank), sc.opening + total(sc.book))
        ties += rec.ties
        explained += rec.explained
        weight += res.stats["assignment_weight"]
    agg.update(n=len(seeds), ties=ties, explained=explained, weight=round(weight, 2))
    return agg


def report(seeds: range = range(1, 21)) -> str:
    h, g = run_eval(seeds, "hungarian"), run_eval(seeds, "greedy")
    hh, gh = run_eval(seeds, "hungarian", hard=True), run_eval(seeds, "greedy", hard=True)
    pct = lambda x: f"{x:.1%}"  # noqa: E731
    lines = [
        f"Synthetic evaluation over {h['n']} seeds (our own generator, not real books).", "",
        "| Measure | Precision | Recall | TP | FP | FN |", "|---|---|---|---|---|---|",
    ]
    rows = [("Match pairs", h["pairs"]), ("Match groups (exact set equality)", h["groups"])]
    rows += [(f"Exception: {c}", h["cats"][c]) for c in CATEGORIES]
    rows += [("Stress, match pairs, Hungarian", hh["pairs"]), ("Stress, match pairs, greedy", gh["pairs"])]
    for name, sc in rows:
        lines.append(f"| {name} | {pct(sc.precision)} | {pct(sc.recall)} | {sc.tp} | {sc.fp} | {sc.fn} |")
    lines += [
        "",
        f"1:1 assignment weight summed over seeds (higher is better): standard Hungarian {h['weight']} vs "
        f"greedy {g['weight']}; stress Hungarian {hh['weight']} vs greedy {gh['weight']}.",
        f"Rec ties out: {h['ties']}/{h['n']} (every month has a planted transposition, so none should tie); "
        f"difference exactly equal to the net of items flagged for review: {h['explained']}/{h['n']}.",
    ]
    return "\n".join(lines)
