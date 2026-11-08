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

**2026-11-07: raw replies saved (logging only).** Every raw model reply,
from the agent model and the extractor, is now saved to
`runs/<run_id>/replies.jsonl` (`llm.set_reply_log`, set by the harness and
the baselines). The extractor replies were already in trace.jsonl; the
agent model's tool-call arguments were too, but no reply of a baseline
was kept, so the cut-off direct runs below could not be read. Nothing the
agent sees or does changes: same prompts, rules, thresholds, conventions.

**2026-11-07: `Provenance.page` may be null.** Needed by the RAG fix below.
Only baseline output uses it; the agent always sets a page, and
`scripts/check_labels.py` now refuses a label value without one. The
scorer counts a null page as wrong provenance (it is in no gold page set).

**2026-11-07: R11 skips values without a page (crash fix).** With
`Provenance.page` nullable, R11 crashed on a baseline record holding such
a value (it sorts values by page). It now leaves those values out: there
is no page text to compare them with. Agent records always have pages, so
R11 gives the same results on them as before; no threshold changed.

## Baseline changes (after the first dev runs)

These fix how the baselines were built, not their scores. Both were found
on the first dev run of each (2026-11-07, at tag agent-freeze-v1) and
changed once; nothing was tried against the scores.

**Direct: fixed 4-page chunks.** The first version sent the whole OCR text
in one call. The input was small (about 10k tokens on either dev report),
but the reply did not fit the 40k-token cap it shares with the agent's
extractor: 26-30k tokens went to reasoning and the JSON was cut off, so
both runs returned 0 values. That measured the token cap, not direct
extraction. Now the text goes in chunks of 4 consecutive pages, with the
same model, prompt and cap; the chunks' values are merged and
deduplicated. The chunk size was set once at 4 and won't be adjusted.

**RAG: a "Page N" label before each image; no page guessing.** The first
version put the page number in a marker above each page's OCR text, with
the image after the OCR text. In several calls every value came back on
the call's first page, and a value with no valid page was also *put* on
the first page by the parser. That was a quarter of the values on both
dev reports (page accuracy 75-77%): on 34/10-7 the CCE table of p.10 was
recorded on p.2, on 6407/9-1 the tables of pp.7-8 on p.3. Now each image
directly follows a "Page N" text label, with its OCR text after it, and
a value whose reply names no valid page gets page null (scored as wrong
provenance), never a guessed page. Each run counts these
(`no_valid_page` in summary.json).

**RAG, second fix: image positions, not page numbers.** The scans print
their own page numbers, and these differ from the PDF's: on 6407/9-1, PDF
p.7 prints "Page 4", p.8 "Page 5", p.9 "Page 6", p.10 "Page 7", p.11
"Page 8" (the report's numbering starts after its cover pages). With a
"Page N" label before each image, the extractor gave the printed number in
two of the five calls on 6407/9-1, for every value of those calls: 97 of
162 values got page null (page accuracy 41%). That is a real-world
property of these reports, not a model quirk: a page number in a reply is
ambiguous between the PDF and the print. Now each image is labelled
"Image i of k", the model gives each value's image position (1..k), the
code maps that to the PDF page, and the prompt says to ignore page numbers
printed on the scans. The agent is not affected: its extractor sees one
page per call and never names a page.

Re-run with image positions (once per dev report, `--final`): no value
without a valid page on either report, and page accuracy 97.2% on
34/10-7 (was 95.3%) and 99.4% on 6407/9-1 (was 41.2%).

**Direct: reporting only.** Named "direct (OCR text only)" in all output,
because it never sees a page image. Each run reports how many chunks were
cut off at the token cap (`truncated_chunks`), and recall both overall
and on the labels of the completed chunks only (`completed_chunks` in
score.json). Nothing else changed. In the re-run 3 of 6 chunks were cut off
on 34/10-7 and 2 of 4 on 6407/9-1, and these are the chunks that hold the
PVT tables. The completed chunks hold only 22 and 1 of the labeled values.
Overall recall is 2.4% and 3.2%. On the completed chunks it is 4.5% and
100%, where 100% is 1 value of 1. The direct baseline therefore mostly
measures that the PVT tables don't fit in a reply under the cap. The
token cap is the agent's and stays the same.

| System | Report | Value | Unit | Recall | Precision | Page | Cut off | No valid page | Cost |
|---|---|---|---|---|---|---|---|---|---|
| direct (OCR text only) | 34/10-7 | 100 | 100 | 2.4 (4.5 on completed chunks) | 27.3 | 0.0 | 3 of 6 chunks | 0 | $0 |
| direct (OCR text only) | 6407/9-1 | 100 | 100 | 3.2 (100 on completed chunks, 1 value) | 62.5 | 20.0 | 2 of 4 chunks | 0 | $0 |
| RAG | 34/10-7 | 99.1 | 98.1 | 84.9 | 92.2 | 97.2 | 0 of 5 calls | 0 | $0 |
| RAG | 6407/9-1 | 100 | 96.8 | 98.1 | 95.7 | 99.4 | 0 of 5 calls | 0 | $0 |
| Agent v1 (mean of 3) | 34/10-7 | 98.0 | 99.4 | 95.0 | 92.9 | 100 | - | - | $0.019 |
| Agent v1 (mean of 3) | 6407/9-1 | 96.9 | 88.6 | 96.8 | 98.3 | 100 | - | - | $0.022 |
| Agent v2 (1 run) | 34/10-7 | 99.1 | 98.3 | 92.9 | 92.1 | 100 | - | - | $0.027 |
| Agent v2 (1 run) | 6407/9-1 | 100 | 95.4 | 96.2 | 96.8 | 100 | - | - | $0.032 |

Value and unit accuracy are over the matched values. For the direct
baseline that is 3 and 5 values.

## Error-injection evaluation: dev check

`eval/perturb_eval.py`, run once on 6407/9-1 (seed 7, share 0.1, `--final`)
only to check that it works; the numbers for the report come from the
test set. Corrupted values are chosen by a hash of each value, so the share
is 10% in expectation: over the 284 dev label values seeds 7-11 select
8-14%, and on this report seed 7 corrupted 24 of 157 first-read candidates
(15%).

| System | Corrupted (realised share) | Detected | Recovered | Clean values named by a check | Cost |
|---|---|---|---|---|---|
| Agent | 24 of 157 (15.3%), 20 added | 11 of 20 | 7 of 23 | 25 of 144 | $0.026 |
| Agent, no recovery | 24 of 141 (17.0%), 23 added | 13 of 23 | 0 of 23 | 11 of 117 | $0.029 |
| RAG record | 11 of 69 (15.9%) | 8 of 11 | - | 19 of 151 | $0 |
| Direct record | 1 of 8 (12.5%) | 1 of 1 | - | 2 of 7 | $0 |

What the run showed about the setup (not to be tuned on):
- A psig/psia swap on a *row pressure* is caught by no rule (0 of 6 in
  the agent run): R1's gauge check compares bubble-point anchors only.
- DL/corrected basis swaps were caught once in 4 (R10).
- The agent run used all 30 steps (forced submit, 26 read_page_text
  calls). Several detected corruptions were flagged "unresolved" or left
  as warnings instead of being reread: recovery here is limited by the
  step budget as much as by detection.
- No false fixes: the agent changed none of the correct values.

## Agent v2: why and what changed

One documented tuning round on the dev reports, after `agent-freeze-v1`.
No test report had been opened (pages, OCR text or images), so the split
rule allows it. It ends with tag `agent-freeze-v2`.

**Why.** The v1 error-injection check on 6407/9-1 (above) showed three
gaps. (1) No rule caught a psig/psia swap on a row pressure, or a unit
read from the neighbouring column unless R1 happened to reject it.
(2) Detected errors often weren't reread: on p.11 the agent added
"unresolved" flags to three R2 errors instead of a targeted reread, and
left an R11 warning and two R6/R8 warnings alone. (3) Both corrupted runs
used all 30 steps and ended in a forced submit, after 26 read_page_text
calls each.

**What changed.**
- **R12, table consistency** (`rules.r12_table_consistency`, warning,
  targeted `reread_page_vision`). A table is the values sharing a page and
  `table_label`. Within it, each property's values should share the unit
  and the Rs/Bo reference basis, and all rows the row-pressure unit; a
  value outside a strict majority (at least `r12_min_values` = 3 values
  stating it) is flagged. "Basis" is the residual-oil vs stock-tank basis
  R10 already reads from the unit and basis text, not the free basis text:
  on the dev labels that text rightly differs row by row (separator stage
  conditions, compressibility intervals, the residual-oil row), and
  comparing it would flag correct values all the time. The row-pressure
  unit is checked because that is exactly the gap in (1).
- **False alarms of R12 on the dev labels** (`scripts/r12_dev_rate.py`):
  6407/9-1 1 of 158, 34/10-7 0 of 126, so 1 of 284 (0.4%). The one is the
  DL residual-oil density on 6407/9-1 p.9, printed in °API while the rest
  of that column is gm/cc: a real feature of the table. Left as is: it
  costs one targeted reread per run, and the reread confirms it.
- **Recovery priority in the system prompt.** When a check names a value
  with `reread_page_vision`, the agent rereads that value with a target
  first, before extracting new pages, reading page text or other fixes.
  R11 and R12 confirmations get a flag ("ocr_mismatch_checked",
  "table_mismatch_checked").
- **read_page_text after extraction.** Once a page is extracted, its text
  can be read once more for the rest of the run (it was: twice more after
  each extraction). Note: in the v1 runs most text reads came *before* a
  page's first extraction (23 of 26 in the corrupted run, 24 of 27 in a
  clean one), which the earlier cap of 2 per page still governs, so this
  cap saves only a few steps.
- **Step budget 40** (was 30). The cost cap stays $0.50; v1 runs cost
  about $0.02.

**Results.**

*Confirmation (one clean run per dev report, `--final`).* Both submitted
on their own, after 39 of 40 steps, with no forced submit. The scores are
close to the v1 mean of 3 (table under "Baseline changes"):

| Report | Version | Value | Unit | Recall | Precision | Page | Steps | Cost |
|---|---|---|---|---|---|---|---|---|
| 34/10-7 | v1, mean of 3 | 98.0 | 99.4 | 95.0 | 92.9 | 100 | 29-30 | $0.019 |
| 34/10-7 | v2 | 99.1 | 98.3 | 92.9 | 92.1 | 100 | 39 | $0.027 |
| 6407/9-1 | v1, mean of 3 | 96.9 | 88.6 | 96.8 | 98.3 | 100 | 28-30 | $0.022 |
| 6407/9-1 | v2 | 100 | 95.4 | 96.2 | 96.8 | 100 | 39 | $0.032 |

v2 recall on 34/10-7 is 2 points under the v1 mean but within the v1
range (92.1-96.8). Both v2 runs used nearly all 40 steps, so the extra
steps went to work rather than to an earlier submit.

*Error injection, 6407/9-1, seed 7, share 0.1.* The selection uses the same
hash, but the realised share depends on which values the extractor offers
in each run:

| | v1 | v2 | v1 no recovery | v2 no recovery |
|---|---|---|---|---|
| Corrupted (realised share) | 24 of 157 (15.3%) | 24 of 156 (15.4%) | 24 of 141 (17.0%) | 24 of 152 (15.8%) |
| Detected (of corrupted values added) | 11 of 20 (55%) | 16 of 20 (80%) | 13 of 23 (57%) | 20 of 24 (83%) |
| Recovered | 7 of 23 (30%) | 17 of 24 (71%) | 0 of 23 | 0 of 23 |
| Clean values named by a check | 25 of 144 | 6 of 135 | 11 of 117 | 10 of 125 |
| False fixes | 0 of 141 | 0 of 132 | 0 of 116 | 0 of 124 |
| Steps, end | 30, forced submit | 40, forced submit | 30, forced submit | 40, forced submit refused |
| Cost | $0.026 | $0.039 | $0.029 | $0.039 |

Per type (detected of added / recovered of scorable):

| Type | v1 | v2 | v1 no recovery | v2 no recovery |
|---|---|---|---|---|
| decimal_shift | 7/7, 4/8 | 5/6, 7/8 | 6/7, 0/8 | 7/8, 0/8 |
| digit_swap | 3/3, 2/4 | 4/4, 4/4 | 4/4, 0/4 | 4/4, 0/4 |
| dl_corrected_mixup | 1/4, 0/4 | 1/4, 0/4 | 1/4, 0/4 | 1/4, 0/4 |
| gauge_absolute_mixup | 0/6, 1/7 | 4/4, 4/5 | 1/7, 0/7 | 7/7, 0/7 |
| unit_swap | 0/0, -/0 | 2/2, 2/3 | 1/1, -/0 | 1/1, -/0 |

Notes:
- R12 closes the psig/psia gap. Gauge/absolute swaps are now caught in
  4 of 4 and 7 of 7 added values (v1: 0 of 6 and 1 of 7). The targeted
  rereads recover 4 of 5.
- Recovery more than doubled (30% to 71%), with no false fixes. Much
  of it is the recovery priority. With rereads disabled, recovery is 0
  while detection is about the same, so detection alone fixes nothing.
- DL/corrected basis swaps are still caught only once in 4 (R10). Neither
  R12 nor the prompt changes address them. This gap remains for the test
  set.
- The v2 no-recovery run did not submit. On its last step the agent
  passed `flags` outside `changes` in update_value, and the base Toolbox
  refuses that call the same way. The forced submit was then refused
  because one R1 error (a GOR read with unit psig) had no "unresolved"
  flag. The metrics are computed on its final working record, as for the
  other runs. This is agent behaviour, not a crash, so nothing was
  changed.
- These are single runs on one dev report. They show that the changes do
  what they were meant to do. They are not the evaluation numbers.

Frozen at tag `agent-freeze-v2` after these runs. From here on, the
agent, its prompts, rules and thresholds don't change except for
documented crash fixes, listed under "Bug fixes after the freeze".

## Test-set labeling

Started 2026-11-07, after tag `agent-freeze-v2`. The test reports get the
same double read as the dev reports (`data/README.md`, "Labeling method"):
Reader A is Claude by eye from the page PNGs, Reader B is
LABEL_CHECK_MODEL, and the comparison applies the existing conventions
(`data/labels/CONVENTIONS.md`, unchanged).

**The test-report guard is lifted for the labeling scripts only.**
`label_reader_b.py`, `compare_labels.py`, `finalize_labels.py` and the new
`label_page_index.py` take `--test`. With it they accept test reports and
build `PageStore(allow_test=True)`, but only through
`labeling.resolve_label_report`, which calls `check_frozen`: the tag
`agent-freeze-v2` must exist, and `src/pvt_agent/agent`,
`src/pvt_agent/validation`, `label_conventions.py` and `CONVENTIONS.md`
must not differ from it, committed or not. The agent, the baselines and
every other script still refuse test reports. Labeling is the one step
that has to read test pages, because their labels are the evaluation's
ground truth. Nothing seen on them goes back into the agent or the
conventions. A labeling question the conventions don't cover goes to
Itoro in the review sheet, and the answer applies to labels only.
