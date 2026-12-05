# ledger-recon

Reconcile a bank statement against a bookkeeping ledger. It matches what it can, explains every match in plain English, sorts what is left into likely causes, and produces a standard bank reconciliation that shows whether the account ties out.

- Bank input: CSV with a column map, or OFX/QFX (SGML v1 and XML v2, parsed by a small built-in parser).
- Ledger input: QuickBooks register or Xero-style CSV, auto-detected or mapped.
- Money is `Decimal` from parse to report. Floats are rejected at the boundary and a test scans the source for `float()`.
- Outputs: `matches.csv`, `exceptions.csv`, `rec.txt`, and a frosted-glass `report.html`.
- One runtime dependency (PyYAML). Python 3.11+.

## How matching works

```mermaid
flowchart TD
    A[Bank lines: CSV / OFX / QFX] --> N[Normalize payees<br/>strip SQ *, PAYPAL *, POS DEBIT, store numbers]
    B[Ledger: QuickBooks / Xero CSV] --> N
    N --> C[1:1 candidates<br/>amount equal or within fee tolerance,<br/>date window, token similarity, check numbers]
    C --> S1[Stage 1: equal amounts<br/>Hungarian max-weight assignment]
    S1 --> S2[Stage 2: one bank item to 1..n book entries<br/>bounded subset-sum, fee slack,<br/>beam search across anchors]
    S2 --> S3[Stage 3: n bank items to one book entry<br/>bounded subset-sum, exact sums]
    S3 --> S4[Stage 4: leftover fee-tolerance pairs<br/>Hungarian]
    S4 --> T[Triage unmatched:<br/>timing / fee or interest / duplicate / needs review]
    T --> R[Bank reconciliation<br/>adjusted bank vs adjusted book]
    R --> O[matches.csv, exceptions.csv, rec.txt, report.html]
```

**Candidates.** A bank line and a book entry are a candidate pair when they have the same sign, are within the date window (3 days for exact, 10 for fuzzy), and the amounts are equal or differ by at most a processor fee (default 3.5% + 0.50, and only in the direction a fee would push it). Equal amounts inside 3 days are "exact". Anything else needs payee similarity of at least 0.5 or a matching check number. Mismatched check numbers veto a pair.

**Payee similarity.** Payees are normalized (processor prefixes, `#1234` store numbers, digit tokens, trailing state codes, filler words like `INC` and `DEPOSIT` removed, a few aliases such as `AMZN` to `amazon`). Similarity blends a soft Dice score and a soft overlap score over tokens, where two tokens count as the same if their character ratio is 0.8 or more. So `SQ *JOES COFFEE 0423` ~ `Joe's Coffee` is 1.0 and `TST* CORNER BAKERY 9752` ~ `Conrer Bakery` is 0.92.

**Global assignment.** 1:1 pairs are chosen by maximum total score using the Hungarian algorithm, run per connected component of the candidate graph so each matrix stays small. Unmatched is always allowed (non-edges cost 0). A greedy "best edge first" baseline is kept for comparison; it is a 1/2-approximation and loses on the stress set below.

**Groups.** For each free anchor, a meet-in-the-middle subset-sum over integer cents looks for items on the other side that sum to it (with fee slack for deposits, exact for everything else). Bounds: at most 16 candidates (closest in date), at most 6 items per subset, at most 50,000 enumerated subsets per half, 0.25 s per search, 256 solutions kept. The result says which cap was hit. Anchors then compete in a beam search (width 64) that picks at most one subset per anchor, never reuses an item, maximizes transactions covered, and breaks ties by smaller fee and closer dates. This joint choice matters: two card deposits on the same day can each "fit" the other's sales, and only the combined view shows which split covers everything.

**Order of stages.** Equal-amount pairs go first because they are the safest. Batch deposits go before fee-tolerance 1:1 pairs so a single day's sales that happens to land inside the fee band cannot steal a multi-day deposit. Group anchors with only one item are allowed in stage 2, so single fee-netted items and multi-item batches compete on equal terms.

**Triage of unmatched items.**

| Category | Rule |
|---|---|
| `bank_fee_or_interest` | Bank-only line whose text names a fee, service charge, interest, overdraft and similar. |
| `duplicate_entry` | Book-only entry with a twin (same amount, similar payee, within 5 days) that is matched or earlier. |
| `timing_difference` | Book-only entry dated in the last 5 days of the period (deposit in transit, outstanding payment), or any uncleared check. |
| `needs_review` | Everything else. If a book and bank review item differ by a multiple of 9 cents with similar payees, the reason points out a likely digit transposition. |

## Usage

```bash
pip install .
ledger-recon demo                          # generate a synthetic month, reconcile it, write demo-out/
ledger-recon demo --ofx                    # same, reading the bank side from the generated OFX file
ledger-recon match bank.csv ledger.csv --map map.yml --out recon-out
ledger-recon match statement.qfx ledger.csv --period-end 2026-03-31
ledger-recon eval --seeds 20               # precision/recall against generator ground truth
```

`match` exits 0 when the rec ties or the difference equals the items flagged for review, and 2 otherwise.

Column map (`examples/map.yml`):

```yaml
bank:
  date: Posted Date
  payee: Description
  amount: Amount            # or inflow: / outflow: for two-column exports
  ref: Check Number
  balance: Balance          # optional; gives the statement ending balance
  date_format: "%m/%d/%Y"
  # negate: true            # card exports where charges are positive
ledger:
  preset: quickbooks        # Date, Ref No., Payee, Memo, Payment, Deposit, Balance  (or: xero)
period_end: 2026-03-31
opening_balance: "0.00"     # used only when a file has no balance column
```

Ending balances come from, in order: `--bank-end` / `--book-end`, the OFX `LEDGERBAL`, a balance column, or opening balance plus the sum of the lines.

## Example reconciliation

From `ledger-recon demo` (seed 7, synthetic data):

```text
Bank reconciliation, period ending 2026-03-31

Balance per bank statement                           11,140.91
  Add: deposits in transit (1)                        2,486.79
  Less: outstanding checks and payments (2)         (1,862.55)
Adjusted bank balance                                11,765.15

Balance per books                                    11,947.19
  Add: interest not recorded (1)                          2.72
  Less: bank fees not recorded (1)                     (12.00)
  Less: processor fees netted in matches (9)          (191.98)
  Add: reversal of duplicate book entries (1)            46.22
Adjusted book balance                                11,792.15

Difference (bank - book)                               (27.00)
  Items needing review, net (2)                        (27.00)
  Unexplained after review items                          0.00

Ties out: NO, difference is fully covered by items needing review
```

The 27.00 is a planted keying error: the books say 69.74, the bank says 96.74. Both items land in `needs_review`, and their reasons say "possible transposed digits". Fix that entry and the rec ties.

Sample match reasons:

```text
exact        amount equal, 1 day apart, payee 'TST* CORNER BAKERY 9752' ~ 'Conrer Bakery' (sim 0.92)
one-to-many  3 book entries sum to 990.63; bank deposit 964.57 is 26.06 less (likely processor fee, 2.6%);
             dates 2026-03-02..2026-03-05 vs 2026-03-07; payee 'SQUARE INC DEPOSIT 4677' ~ 'Square card sales'
one-to-many  3 book entries sum to 4,676.41; bank deposit 4,676.41 exactly; payee 'DEPOSIT DELTA DESIGN' ~ 'Delta Deign'
```

## Accuracy

**These numbers come from our own synthetic generator, not from real books.** The generator builds a small-business month (card purchases, rent and contractor checks, payroll, client invoices including one split deposit and an optional PayPal payment net of fees, daily card sales batched into deposits net of processor fees, several Amazon charges booked as one bill, bank-only fees and interest, payee typos in about a quarter of book entries, one duplicate entry, uncleared late checks, a deposit in transit, and one transposed amount). It knows the right answer for every line. The engine's rules were written with this generator in view, so treat the table as a regression check, not as evidence about real-world accuracy.

Twenty seeds, `ledger-recon eval --seeds 20`:

| Measure | Precision | Recall | TP | FP | FN |
|---|---|---|---|---|---|
| Match pairs | 99.5% | 99.5% | 1088 | 6 | 6 |
| Match groups (exact set equality) | 99.4% | 99.4% | 839 | 5 | 5 |
| Exception: timing_difference | 100.0% | 100.0% | 62 | 0 | 0 |
| Exception: bank_fee_or_interest | 100.0% | 100.0% | 49 | 0 | 0 |
| Exception: duplicate_entry | 100.0% | 100.0% | 20 | 0 | 0 |
| Exception: needs_review | 100.0% | 100.0% | 40 | 0 | 0 |
| Stress, match pairs, Hungarian | 98.1% | 98.1% | 1159 | 23 | 23 |
| Stress, match pairs, greedy | 97.2% | 96.5% | 1141 | 33 | 41 |

- Match pairs count every (bank line, book entry) link implied by a match. Groups require the exact same set on both sides.
- A duplicate pair is scored symmetrically: matching the copy and flagging the original counts as correct.
- The remaining errors are card batches where two different splits of the same week's sales both fit inside the fee band.
- The stress set adds identical weekly charges whose posting lag varies 0 to 6 days, so only dates separate them. Total 1:1 assignment weight: Hungarian 632.02 vs greedy 626.53. On the standard set the two tie (551.77 each).
- Every month has a planted transposition, so 0/20 tie out by design. In 20/20 the difference equals exactly the net of the items flagged for review. With the transposition turned off, the rec ties in 20/20 seeds (`tests/test_rec.py` checks seeds 1 to 7). That is close to guaranteed by construction, because every unmatched item lands on one side of the rec; the tie is a real check only when the ending balances come from the files (OFX `LEDGERBAL` or a balance column), which is how the demo runs.

## Limits

- Real exports are messier than the generator: multi-currency, pending vs posted lines, reversed charges, opening items carried from earlier periods. None of those are handled.
- Triage is rule-based. Fee detection depends on wording; a bank-only line called "ADJUSTMENT" goes to review. Timing uses a fixed 5-day window, so a deposit booked mid-month that never reached the bank is "needs review", not "in transit".
- Processor fee slack is one percentage plus a fixed amount (3.5% + 0.50 by default). Processors with higher fees, monthly fee debits, chargebacks, or refunds netted into deposits will fall out to review.
- Subset-sum is bounded on purpose. Batches larger than 6 items, or windows with more than 16 similar candidates, are not searched in full; the stats flag when a cap was hit.
- Many-to-many matches (several deposits vs several invoices with no clean split) are not attempted.
- Similarity is token-based with a small alias table. Payees with no shared words (a bank descriptor that is just a reference number) rely on amount and date alone.
- Date formats are guessed from a short list unless `date_format` is set. Day-first dates such as 03/04/2026 are read month-first unless told otherwise.
- The HTML report loads its fonts from Google Fonts; offline it falls back to system fonts.

## Development

```bash
pip install -e ".[dev]"
python -m ruff check .
python -m pytest -q
```

Tests cover the OFX parser (SGML, XML, round trip), payee normalization, subset-sum bounds and budgets, assignment optimality against brute force and one-use-per-transaction, the rec tying out, and Decimal-only money (float rejection, a source scan for `float()`, and type checks on every money output).

## Related projects

- [receipt-cat](https://github.com/chasebuilds/receipt-cat): categorizes the bank lines before or after reconciliation.
- [ar-aging](https://github.com/chasebuilds/ar-aging): receivables aging, DSO and collections drafts.
- [ap-match](https://github.com/chasebuilds/ap-match): accounts payable side, three-way match, duplicate invoices and vendor checks.
- [pdf2sheet](https://github.com/chasebuilds/pdf2sheet): pulls tables and bank statements out of PDFs into typed Excel first.
- [fixed-assets](https://github.com/chasebuilds/fixed-assets): asset register and depreciation schedules, book and MACRS.
- [budget-var](https://github.com/chasebuilds/budget-var): budget vs actual pack with materiality, flex budgets and a backtested forecast.
- [je-testing](https://github.com/chasebuilds/je-testing): journal entry testing for audit, Benford and rule-based risk scoring
- [bank-rules](https://github.com/chasebuilds/bank-rules): bank feed rule engine with conflict and shadowing lint
- [nacha-lint](https://github.com/chasebuilds/nacha-lint): ACH file validator

## License

MIT, see [LICENSE](LICENSE).
