# Findings

Notes for the project report. Dev reports only (CLAUDE.md, the split rule).

## R11: OCR cross-check of vision readings

**What it does.** For every value the vision extractor read, R11 checks that
the number appears in the same page's Tesseract OCR text. Numbers are
compared by their significant digits, so trailing zeros, a dropped leading
zero, decimal commas, thousands separators and "x 10-4" multipliers all
match. A few OCR quirks seen on the dev pages are repaired first
(`validation/ocr_match.py`). A miss is a **warning** with a targeted reread
(`reread_page_vision`). A page is skipped when under 80% of its values
appear in its OCR text (pages with at least 4 values); the OCR layer is then
too poor to say anything.

**False-alarm rate on the dev labels.** The labels are correct values, so
every R11 warning on them is a false alarm (`scripts/r11_dev_rate.py`):

| Report | Values | Warned | Rate | Pages skipped | Values unchecked |
|---|---|---|---|---|---|
| 6407/9-1 (Core Lab 1984) | 158 | 0 | 0.0% | 0 | 0 |
| 34/10-7 (1983) | 126 | 3 | 2.4% | 4 | 88 |
| Both | 284 | 3 | 1.1% | 4 | 88 |

On 34/10-7 the three warnings are OCR digit errors on correct values:
0.837 on p.22 (OCR "0.637"), 0.767 on p.22 (OCR "0.747") and 0.673 on p.8.
The skipped pages and the share of their labeled values found in the OCR
text are p.4 (0%, no numbers OCR'd at all), p.10 (79%), p.12 (71%) and
p.20 (64%). So on this report R11 checks only 38 of 126 values (30%). p.10
sits just under the 0.8 threshold; an agent record with slightly different
values can tip it over, as in the round-1 run.

Before the repairs and the page gate, R11 warned on 37 of the 126 values.

**In agent runs (tuning round 1).** On 34/10-7, R11 raised 5 warnings (4 on
p.10, 1 on p.22). All 5 values were correct. The agent reread each one
with a target in a single step, got the same number back and flagged it
`ocr_mismatch_checked`. That cost one step and five extractor calls, and
caught nothing. On 6407/9-1 R11 never fired.

**The case R11 cannot catch.** In the first 34/10-7 run the extractor read
the separator gas gravity at 100 Barg (p.22) as 0.747. The page prints
0.767, and the label has 0.767. The OCR text of p.22 also says "0.747", so
the misread *is* in the OCR text and R11 passes it. The two readings are
not independent: the extractor is sent the OCR text as a hint with the
image, and here it seems to have followed the hint. An OCR digit error the
extractor copies can't be found by comparing the two readings. Catching it
would need a reading without the hint, or a second vision model.

**Summary.** On clean OCR (6407/9-1) R11 costs nothing, but there is also
nothing there for it to catch. On poor OCR (34/10-7) most values go
unchecked, the few warnings are false alarms, and the one real misread
seen on dev passes, because the OCR made the same mistake. R11 is left
as it is (tuning round 2). Its value on the test reports will show in the
anomaly-detection metric.

## Confirmation runs before the freeze

Three eval runs per dev report, `--final` (nemotron extractor, no
fallback), at commit 721c976. All six submitted, so the agent was frozen
at tag `agent-freeze-v1`.

| Report | Run | Steps | Submit | Value | Unit | Recall | Precision | Page | Cost |
|---|---|---|---|---|---|---|---|---|---|
| 34/10-7 | 1 | 30 | own | 99.2% | 100% | 96.0% | 98.4% | 100% | $0.019 |
| 34/10-7 | 2 | 29 | own | 95.7% | 98.3% | 92.1% | 87.9% | 100% | $0.021 |
| 34/10-7 | 3 | 30 | forced (9 warnings left) | 99.2% | 100% | 96.8% | 92.4% | 100% | $0.016 |
| 6407/9-1 | 1 | 29 | own | 95.2% | 94.6% | 93.0% | 99.3% | 100% | $0.021 |
| 6407/9-1 | 2 | 28 | own | 95.5% | 71.3% | 99.4% | 96.9% | 100% | $0.021 |
| 6407/9-1 | 3 | 30 | own | 100% | 100% | 98.1% | 98.7% | 100% | $0.024 |

Run-to-run spread is large for the same setup: precision on 34/10-7
ranges from 88% to 98%, and unit accuracy on 6407/9-1 from 71% to 100%. The
test-set comparison should be read with that spread in mind.

## Bug fixes after the freeze

After `agent-freeze-v1` only documented bug fixes may change the agent's
prompts, rules, thresholds or conventions (CLAUDE.md, the freeze rule).
Each one goes here: date, commit, what was wrong, what changed.

None so far.
