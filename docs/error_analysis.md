# Post-hoc analysis: errors in the final test-set evaluation

**This is a post-hoc analysis.** It was done on 2026-11-09, after the final
evaluation (protocol `final-2026-11-07`, `results/final/`) was finished and
committed. It is read-only. Nothing in the agent, rules, prompts,
conventions, scorer, labels or official results changed because of it.
The official numbers are still the ones in `results/final/`. Where this
document counts things differently, for example spelling-only unit
differences, it says so. Those counts are explanations, not replacement
scores.

**Method.** The scripts are in `analysis/`, and their full tables are in
`analysis/out/`; `python analysis/run_all.py` rebuilds them. They read:

- the official run list, `results/final/manifest.jsonl`;
- each run's trace, record and perturb files under `runs/`;
- the final labels.

The agent's working record is replayed from the trace, which logs every
change with the full value before and after. At each check point the
frozen rules are re-run on the replayed record. This reproduces all 2,987
non-R11 findings the agent was shown. It also reproduces the official
false-fix values run by run.

No test page and no OCR text was opened. R11, the OCR cross-check, was
therefore not re-run. Where R11 matters, its share comes from the
official counts: the official count minus the recomputed count is exactly
the number of values only R11 named.

The unit comparison uses the frozen unit parser plus a short list of
spellings it doesn't know (`analysis/unit_classes.py`), and every match
that relies on that list is marked. The list was written from the units
seen in the final runs and is used only here.

## 1. False fixes

**Denominators.** A false fix (`eval/perturb_eval.py`) is a value that
meets four conditions:
- it was not corrupted;
- when the agent added it, it read a label correctly (number and unit);
- the agent then changed or removed it;
- its label is not correctly matched in the submitted record.

| agent | runs | uncorrupted values added | correct when added (the denominator) | of those, reading a label another value also reads | false fixes |
|---|---|---|---|---|---|
| with recovery | 16 | 1,607 | **1,099** | 57 | 206 |
| no recovery | 8 | 832 | **565** | 31 | 13 |

So 1,099 and 565 are the uncorrupted values that were correct the moment
they were added, summed over the runs. They include a few values that
read the same label as another value (57 and 31). A value that was wrong
when added is not in the denominator. "Correct" uses the scorer's rules:
the number within 0.5% after conversion, and the unit text equal up to
typography.

**What changed.**

| change (as added -> as submitted) | with recovery | no recovery |
|---|---|---|
| unit text only | **205** | 0 |
| removed | 1 | 6 |
| test type (some also pressure or property) | 0 | 6 |
| pressure only | 0 | 1 |

**The 205 unit changes are all the same unit, respelled.**

| kind of unit change | false fixes | examples (old -> new, count) |
|---|---|---|
| typography only | 149 | `centipoises -> cP` (44), `Gms/Cc -> g/cm3` (38), `V/Vpb -> V/Vb` (35), `CENTIPOISES -> cp` (14) |
| basis words dropped | 56 | `bbl/Std bbl -> bbl/bbl` (39), `Std cu ft/Std bbl -> scf/bbl` (12), `Std cu ft/std bbl -> scf/bbl` (5) |
| a different unit | 0 | |

None of the old units is recognised by the frozen parser; every new one
is. The 56 basis-word drops lose the "per standard barrel" text, but the
number and the physical unit stay right.

**Which check triggered them.**
- Before the first change, R1 ("unit not recognised") had named the
  value in 205 of 206 cases: R1 alone in 200, R1 with R12 in 5.
- The agent's own reason cites R1 in 165 of them.
- The one case no check prompted is the only genuine false fix with
  recovery. On 34/10-3 the agent removed a DL value (1.0512 at 1 bar) as
  a "duplicate" of another value, and that other value doesn't match the
  label.
- All 13 false fixes without recovery are genuine, and no check prompted
  them. They are all from one run (2/4-3, seed 7). There, with page
  rereads blocked, the agent re-labelled 13 CCE relative volumes as DL
  values or as "not a target" columns (for example, "gas viscosity column
  (0.01005 cP)"). It was reasoning from the OCR text and was wrong.

**Net effect per seed.** Here "recovered" means corrupted values that are
correct in the final record. "Genuine" means correct values that ended up
with a wrong number, test type or pressure, or were removed.

| agent | seed | runs | recoverable | recovered | correct values broken (genuine) | spelling-only respellings | net, genuine harm only | net, every false fix |
|---|---|---|---|---|---|---|---|---|
| with recovery | 7 | 8 | 58 | 21 | 1 | 103 | **+20** | -83 |
| with recovery | 8 | 8 | 55 | 27 | 0 | 102 | **+27** | -75 |
| no recovery | 7 | 8 | 55 | 12 | 13 | 0 | **-1** | -1 |

Counting genuine harm only, recovery is clearly positive: +20 on seed 7,
against -1 for the same seed without recovery. Counting every false fix
makes it strongly negative. Almost all of that comes from the agent
rewriting unit spellings to satisfy R1, not from changing numbers.

## 2. Why the no-recovery agent "recovered" 21.8%

In the ablation, the agent can't reread a page. A value that some check
has named can only get flags. On test, 12 of 55 recoverable corruptions
still ended correct.

| path | corruptions |
|---|---|
| the agent changed the corrupted value back with `update_value`, before any check named it | 10 |
| the corrupted candidate was never added; the same value printed on another page matched the label (p.27, p.3) | 2 |

All 10 of the agent's own fixes were possible because the block applies
only once a check has named the value. 9 of the 10 came before the
agent's first `run_checks`. On 7/12-6 it ran no checks until step 38 and
fixed 8 values on the way:
- 5 psia row pressures, set back to PSIG "to the table header";
- 3 decimal shifts, checked against the OCR text ("Row at 599 PSIG reads
  1.2678 in page text"). Reading the text stays allowed in the ablation.

The other two own fixes were a psia row pressure on 7/8-3 and a
reservoir temperature on 34/10-3. The 34/10-3 fix came after the first
check, but no check named that value.

On dev, the same ablation recovered nothing. On the v2 run
(`perturb-norecovery-20261107-180925`, 6407/9-1) the agent ran
`run_checks` at step 26, before changing any value. Every corruption a
check named was then locked. (The earlier v1 run, `-162138`, also
recovered 0 of 23.)

So the ablation blocks rereads and changes to *flagged* values. It does
not block the agent from checking values against the OCR text itself
before running the checks. That self-checking is behaviour that comes
with the agent, so the 21.8% is real, but it is not the effect of the
check-and-recover loop.

## 3. False alarms: checks naming uncorrupted values

| system | clean values | named (official) | named by rules other than R11 | named only by R11 |
|---|---|---|---|---|
| Agent, with recovery | 1,607 | 835 (52.0%) | 824 (51.3%) | 11 (0.7%) |
| Agent, no recovery | 832 | 436 (52.4%) | 429 (51.6%) | 7 (0.8%) |
| RAG record + rules | 4,116 | 2,028 (49.3%) | 2,010 (48.8%) | 18 (0.4%) |
| Direct record + rules | 1,450 | 523 (36.1%) | 523 (36.1%) | 0 |

By rule, for the agent with recovery (shares of the 1,607 clean values;
a value named by two rules counts for both):

| R1 | R9 | R4 | R12 | R8 | R6 | R3 | R5 | R10 | R2, R7 | R11 only |
|---|---|---|---|---|---|---|---|---|---|---|
| 47.0% | 1.9% | 1.6% | 1.1% | 0.9% | 0.5% | 0.2% | 0.1% | 0.1% | 0 | 0.7% |

R1 is the only rule naming 727 of the 835 flagged clean values (87%).
RAG and direct show the same pattern. For direct the second rule is R9
(9.2%): direct reads overlapping chunks of text and transcribes repeated
values.

**R1 on clean values, by what the unit text is** (first R1 finding on each value):

| R1 finding | Agent, with recovery | Agent, no recovery | RAG | Direct |
|---|---|---|---|---|
| a real unit spelled in a way the frozen parser doesn't know (`centipoises`, `Gms/Cc`, `bbl/Std bbl`, `V/Vpb`, `Std cu ft/Std bbl`, `mPa:s`) | 263 (35%) | 135 (35%) | 476 (27%) | 127 (37%) |
| bare `bar`/`BAR`/`psi`: gauge or absolute? (mostly condition pressures in the metric reports) | 255 (34%) | 152 (39%) | 919 (52%) | 131 (38%) |
| not a parseable unit: mostly the condition pressure `BAR (psig)` (34/10-1 prints bar with psig in brackets), also basis phrases and multipliers (`x 10-6`) | 165 (22%) | 62 (16%) | 221 (12%) | 72 (21%) |
| no unit printed | 71 (9%) | 40 (10%) | 161 (9%) | 14 (4%) |
| gauge/absolute mix-up between bubble points | 1 | 0 | 5 | 2 |
| all R1 | 755 | 389 | 1,782 | 346 |

So about a third of R1's false alarms are spellings the frozen parser
doesn't know: 263 of the agent's 835 flagged clean values (31%), or 16% of
all clean values. Another third are bare pressure units the parser can't
place as gauge or absolute. The test reports use a unit vocabulary the
dev reports didn't (section 9).

**What this does to the detection rate.** R1 names about half of the
clean values, so a corrupted value named only by R1 was often named
because of its unit spelling, not because of the corruption.

| system | detected (official) | detected by R1 alone | detected by another rule |
|---|---|---|---|
| Agent, with recovery | 133 of 148 (89.9%) | 39 | 94 (63.5%) |
| Agent, no recovery | 73 of 91 (80.2%) | 22 | 51 (56.0%) |
| RAG record + rules | 465 of 488 (95.3%) | 116 | 349 (71.5%) |
| Direct record + rules | 121 of 142 (85.2%) | 45 | 76 (53.5%) |

Of the agent's 39 R1-only detections, only 1 is a unit swap, the
corruption R1 is meant to catch. 20 are decimal shifts that R1 named for
their unit spelling. On dev, every detection came from a rule other than
R1 (16 of 20).

## 4. Unit errors in the clean runs

Every scorer pair with a unit mismatch (24 runs per system):

| class | Agent | RAG | Direct |
|---|---|---|---|
| a. same unit, spelled differently | 380 (59%) | 157 (52%) | 51 (61%) |
| b. convertible, but a different unit | 7 (1%) | 4 (1%) | 1 (1%) |
| c. wrong unit | 21 (3%) | 4 (1%) | 16 (19%) |
| d. missing (the label has a unit) | 86 (13%) | 78 (26%) | 12 (14%) |
| e. unit text where the label has none (`V/Vsat` column symbol) | 134 (21%) | 55 (18%) | 3 (4%) |
| f. the label's unit is a phrase, not a unit (e.g. `PER BARREL OF RESIDUAL OIL`) | 14 (2%) | 4 (1%) | 0 |
| all mismatches | 642 | 302 | 83 |
| official unit accuracy | 74.8 | 83.9 | 87.3 |
| unit accuracy if a. and e. counted as right | 95.0 | 95.2 | 95.6 |

**Where the agent's mismatched units came from:**

| origin | mismatches | a. spelling | c. wrong | other |
|---|---|---|---|---|
| unit as extracted | 354 | 133 | 0 | 221 (mostly d. and e.) |
| changed by `update_value` after an R1 finding | **276** | 247 | 9 | 20 |
| changed by `update_value` without an R1 finding | 12 | 0 | 12 | 0 |

Over the clean runs, 276 of the agent's 642 unit mismatches (43%) are
units it rewrote after R1 said the printed unit wasn't recognised. 247 of
those are the same unit in another spelling.

All 21 genuinely wrong units are from one run, `clean/agent/2_11_6_S/r2`.
There the agent's bulk unit edits landed on the wrong value ids: oil
densities got `scf/bbl` and `cP`, and Bo and Rs values got `g/cm3`.
Unit accuracy on spelling alone is about the same for the three systems
(95%). The agent's lower official score comes from units stored as
printed and then rewritten.

## 5. The 5 agent runs that didn't submit

All five used the 40 steps. Two tried to submit at step 40 themselves and
were refused; the harness's forced submit was then refused for all five.

| run | unit-changing updates | `convert_units` calls (trying spellings) | first `run_checks` (step) | blocked by |
|---|---|---|---|---|
| 2/11-6 S r1 | 41 | 0 | **39** | 10 R1 "not recognised", 1 R6 |
| 2/11-6 S r2 | 70 | 17 | 31 | 20 R1 "not recognised", 22 R1 wrong-kind units (its own mis-targeted edits, section 4), 1 R6 |
| 2/11-6 S r3 | 95 | 26 | 24 | 2 R1 "not recognised", 1 R6 |
| 2/4-5 r1 | 34 | 4 | 24 | 1 R1 (`scf per bbl of residual oil`) |
| 34/10-1 r2 | 9 | 0 | 21 | 1 R10 (a DL GOR printed in SCF/STB) |
| mean of the 19 that submitted | 9.7 | 3.0 | 23.1 | – |

**How the steps were spent.** Apart from the updates, the five runs look
like the submitted ones (`analysis/out/non_submits.md`):

| steps that included | the five runs | mean of the 19 that submitted |
|---|---|---|
| reading text | 10–15 | 11.3 |
| extracting | 8–12 | 10.8 |
| adding | 4–8 | 5.6 |

Every table page was covered.

**Why the 2/11-6 S runs failed.** This report prints `Std cu ft/Std bbl`,
`bbl/Std bbl`, `cu ft/Std cu ft` and `centipoises`, none of which the
frozen parser knows. Each draws an R1 error, and an error blocks submit
unless the value is flagged "unresolved". The agent spent its steps
respelling units (up to 95 unit updates) and testing spellings with
`convert_units`, instead of flagging them. The first run ran the checks
only at step 39.

All three runs also kept one R6 finding: the largest DL Bo (1.616) is at
3468 psia, not at Pb (3445 psia). That is how the report prints it, a
limit of R6 rather than an extraction error.

**The other two runs.** Each was blocked by a single unflagged finding:
- 2/4-5: one R1 on `scf per bbl of residual oil`;
- 34/10-1: one R10 on a DL GOR printed per stock-tank barrel.

## 6. Precision on 15/9-19 A

All extras over the 3 runs per system:

| class | Agent | RAG | Direct |
|---|---|---|---|
| a. target property the labels left out | 0 | 0 | 2 |
| b. non-target under the conventions (bottom-hole *flowing* temperatures 112.3 and 110.8 °C, not labeled by `reservoir_temperature_explicit`) | 6 | 10 | 0 |
| c. wrong value | 1 | 1 | 2 |
| d. a labeled value with another test type (not one of the three asked-for classes, but most extras are this) | 18 | 20 | 4 |
| extras / predicted | 25 / 47 | 31 / 57 | 8 / 11 |
| precision, pooled over the 3 runs (the main table shows the mean of the runs) | 46.8 | 45.6 | 27.3 |
| precision if d. were paired | 85.1 | 80.7 | 63.6 |

**Most extras are labeled values with another test type.** Table 3.2
(p.39) is a summary of the measured values from DST 2A and 2B. The labels
give its Pb, oil density and viscosity the test type UNKNOWN; the systems
call them DST. The scorer pairs only within one test type (except for
reservoir conditions), so each of these values counts as missed and as an
extra.

In one agent run (r3), the R9 conflict "GOR 90 (DST) vs 111.8 (DST)"
(section 7) made the agent retype the measured GORs 90 and 80 as
SEPARATOR. That turned two correct values into extras.

**The rest.**
- Class c is the oil density 726 kg/m3 for test 2B. Each system read it
  once, but both readers labeled 720 for both tests. Direct also misread
  a viscosity of 0.790 as 9.79.
- Class a is direct's p.33 sentence: "the temperature in the reservoir
  of approximately 112.3 °C has been collected from the flowing
  temperature during the test 2".

**For Itoro to decide (labels unchanged):**
1. Is 2B's oil density 720 or 726 kg/m3? Both readers read 720, and
   every system read 726 once.
2. The p.33 sentence calls 112.3 °C "the temperature in the reservoir".
   Under `reservoir_temperature_explicit`, that may be a reservoir
   temperature the labels left out.
3. The flowing bottom-hole pressures (210 and 326.5 bar) are labeled as
   `reservoir_pressure` (decision D2). The flowing temperatures in the
   same cells are not labeled. That asymmetry costs 6–10 extras on this
   report.

The page images settle all three: see "Label issues found after
evaluation" below.

## 7. Escalation: findings that suggest asking the user

Only one finding suggests `ask_user`: R9's warning on two conflicting
values for the same quantity at the same conditions, when nothing in test
type or basis explains the difference. The official ask_user count is 0
because the eval-mode prompt tells the agent that `ask_user` "is
unavailable (it returns at once); record ambiguities in flags instead".
The agent never called it.

These conflicts came up as 82 pairs in 23 of the 48 agent runs (clean and
injection). 45 of the pairs were solution GORs; gas gravity (10) and Pb
(9) were next.

| shown to the agent | what it did | still there at the end | pairs |
|---|---|---|---|
| yes | nothing | yes | 35 |
| yes | added an "unresolved" flag | yes | 20 |
| yes | added another flag | yes | 3 |
| yes | changed a reading field | no 2, yes 1 | 3 |
| yes | removed one value | no | 1 |
| no (beyond the 40 findings shown) | nothing | yes | 14 |
| no | added an "unresolved" flag | yes | 4 |
| no | changed a reading field | no 1, yes 1 | 2 |

Instead of asking, the agent:
- did nothing in 49 of 82 cases. 14 of those were never shown, because
  `run_checks` returns at most 40 findings and R1 filled the list;
- flagged the conflict as "unresolved" in 24 cases, which is what the
  prompt asks for;
- settled it by a change in 5 cases and a removal in 1. One of the
  changes is the 15/9-19 A test-type change in section 6, which made a
  correct pair wrong.

78 of the 82 conflicts were still there at submit.

## 8. Demo check: three known traps

**7/12-6, the printed 2.0664 (p.7, 202 psig).** It is a CCE relative
volume, not a DL value. The page prints 2.0664 between 2.4349 at 260 psig
and 4.2259 at 144 psig, probably a typing error for 3.0664. It is labeled
as printed, with a note.

| run | rules naming it | what the agent did | submitted |
|---|---|---|---|
| clean r1, r2, r3 | none | nothing | 2.0664, no flag |
| recovery s7 | R11 (shown) | nothing. The extractor itself read 3.0664, so R11 found the number missing from the OCR text; the agent didn't act on it | 3.0664 (doesn't match the label) |
| recovery s8 | none | nothing | 2.0664, no flag |
| no recovery s7 | none | while fixing a corrupted row pressure, it added "unresolved: printed 2.0664 at 202 PSIG breaks monotonic increase from 2.4349 at 260 PSIG; page reread disabled, value kept as printed" | 2.0664, flagged |

No frozen rule catches this anomaly. R4 only checks which side of 1.0 a
CCE relative volume is on, and 2.0664 is above 1 below Pb, as it should
be. R3 checks trends only in DL tables. The agent noticed it on its own
once in 6 runs.

**7/12-6, the "Well N-4A" header.** The DL table (p.12) and the viscosity
table (p.15) carry the header "File RFLA 81221, Well N-4A", but their
values belong to this study and are labeled (69 on p.12, 20 on p.15).
- No run mentioned N-4A or flagged a value because of it. The header
  didn't stop the agent from taking the values: p.15 was added in 5 of 6
  runs. One run ran out of steps first.
- p.12 is a different story. It is missing from the coverage page index
  in every run, because the rotated page's OCR text has no PVT terms the
  index recognises. The agent read it only in the 2 clean runs that swept
  every page (67 of 69 values). In the other 4 runs it added nothing from
  p.12. That is 69 of 7/12-6's 222 labels, and it is why 7/12-6 recall
  ranges from 56% to 92%.

**7/8-3, the "spurious" 1.7777 (p.7, 574 psig).** The lab circled it by
hand as a "Spurious Data Point". It is labeled, with the basis note
"marked spurious by lab".
- All 6 runs added it, and no rule named it.
- Two clean runs flagged it `handwritten` (they noticed the circle); none
  wrote "spurious".
- In two of the three injection runs its row pressure was corrupted to
  psia. The agent set it back to PSIG in both (once after R12 named it).
  The value itself was kept every time.
- It ended matching the label in every run. The lab's judgment that the
  point is spurious reached the record in no run.

## 9. Dev vs test

| agent metric | dev (v2, 2 clean runs) | test (24 clean runs) |
|---|---|---|
| value accuracy | 99.6 | 97.2 |
| unit accuracy | 96.7 | 74.8 |
| recall | 94.7 | 79.6 |
| precision | 95.7 | 89.9 |
| page accuracy | 100.0 | 99.3 |
| submitted | 2 of 2 | 19 of 24 |
| labeled values per report | 142 | 133 |
| cost per run | $0.030 | $0.032 |
| error injection: detected | 80.0% (16 of 20) | 89.9%; **63.5%** without R1-only detections |
| error injection: recovered | 70.8% (17 of 24) | 42.5% (48 of 113) |
| error injection: false fixes | 0 of 132 | 206 of 1,099 (1 genuine) |
| clean values named by a check | 4.4% | 52.0% |

Dev is the two v2 confirmation runs and the v2 injection run on 6407/9-1,
rescored with the current scorer. Dev numbers are single runs on two
reports.

**Main reasons for the gap:**

1. **Unit vocabulary.**
   - The size of the gap: none of the dev labels' units is unknown to
     the frozen parser, against 16.8% on test. For condition pressures
     the parser can't settle, it is 2.7% against 25.6%: bare `bar` and
     `BAR (psig)` in the metric reports.
   - The direct effect: R1 named about half of all clean values on test,
     against 4–8% on dev.
   - The downstream effects, all traced to that:
     - the unit rewrites (unit accuracy, and 205 of 206 false fixes);
     - the R1-inflated detection rate;
     - the 40-finding list filling up with R1, which hid other findings,
       including 20 of the 82 ask_user conflicts;
     - steps spent on spellings, three of the five non-submits.
   - It also lowered recovery. Of the 46 corruptions that were detected
     but not recovered:
     - for 18, the agent was shown the finding and changed only the
       unit text (sometimes the number too) without rereading;
     - for 10, the finding never reached it.
     On dev every detected corruption but one was recovered
     (`analysis/out/dev_vs_test.md`).
2. **Coverage.** The rotated DL page of 7/12-6 is not in the page index
   (section 8). It accounts for 69 labels in 4 of the 6 runs on that
   report.
3. **Report types and test-type conventions.** 15/9-19 A is a completion
   report with one summary table. The labels' UNKNOWN test types and the
   systems' DST don't pair (section 6). This costs recall and precision
   there for every system.
4. **Step budget.** The test reports aren't larger per report than dev
   (133 against 142 labels). But the steps that went into units left
   some runs short (2/11-6 S, and the recovery run on 7/12-6 that ran out
   of steps before p.15).

## Label issues found after evaluation

The three 15/9-19 A questions from section 6 were checked on the page
images (`data/pages/3145_15_9_19_A_COMPLETION_REPORT/page_39.png` and
`page_33.png`) on 2026-11-09, after the evaluation. **The official labels
and results are not changed.** The corrections are applied only in a
separate sensitivity rescore (`analysis/sensitivity_15_9_19A.py`).

1. **Oil density, test 2B: the page prints 720, and the label is right.**
   - Table 3.2 on p.39 reads "720 kg/m3" in both the 2A and the 2B
     column; a zoomed crop leaves no doubt.
   - The 726 that each system read once is a misread. The likely source
     is the gas gravity "0. 724 (air = 1)" printed in the row below.
   - So the three 726 extras in section 6 (class c) are real errors.
     No correction is needed.
2. **p.33 states a reservoir temperature, and the labels have none.**
   - Section 3.2 "Temperature Analysis" says that, because the log
     temperatures could not be extrapolated, "the temperature in the
     reservoir of approximately 112.3 °C" was taken from the flowing
     temperature of test 2.
   - The report thus adopts 112.3 °C as its reservoir temperature.
   - The convention `reservoir_temperature_explicit` asks for the words
     "reservoir temperature". The page doesn't use that literal phrase,
     but it says the same thing.
   - Direct's two p.33 extras (section 6, class a) are therefore correct
     values the labels miss.
3. **The flowing pressure and temperature are labeled asymmetrically.**
   - p.39 prints one cell per test: "Bottom hole flowing pressure /
     temperature: 210 bar / 112.3 °C" (2A) and "326.5 bar / 110.8 °C"
     (2B).
   - The labels keep both pressures as `reservoir_pressure` (decision
     D2) and neither temperature (`reservoir_temperature_explicit`).
   - Nothing on the page calls either half a reservoir value. The table
     gives the reservoir pressure separately: "Estimated initial
     pressure 336.5 bar". The next row shows the flowing pressures are
     drawn down: "approx. 120 bar" for 2A and "approx. 8.2 bar" for 2B.
   - Physically, then, the flowing pressures are not reservoir pressure.
     Either both halves of the cell should be labeled, or neither.

**Sensitivity rescore.** All systems' clean records are scored with the
frozen scorer against three in-memory variants of the 15/9-19 A labels:
- **minimal:** add the p.33 reservoir temperature 112.3 °C (UNKNOWN, p.33);
- **strict:** minimal, and drop the two flowing pressures (neither half
  of the cell is labeled);
- **inclusive:** keep the flowing pressures and add the flowing
  temperatures 112.3 and 110.8 °C as `reservoir_temperature` (both
  halves labeled), with p.33 as an `also_on_pages` restatement of 2A's
  112.3.

Scores on 15/9-19 A, 3 runs pooled:

| system | labels | labeled values | recall | precision |
|---|---|---|---|---|
| Agent (v2) | official | 15 | 48.9 | 46.8 |
| | minimal | 16 | 50.0 | 51.1 |
| | strict | 14 | 42.9 | 38.3 |
| | inclusive | 17 | 51.0 | 55.3 |
| Conventional RAG | official | 15 | 57.8 | 45.6 |
| | minimal | 16 | 60.4 | 50.9 |
| | strict | 14 | 57.1 | 42.9 |
| | inclusive | 17 | 62.7 | 56.1 |
| Direct LLM | official | 15 | 6.7 | 27.3 |
| | minimal | 16 | 10.4 | 45.5 |
| | strict | 14 | 11.9 | 45.5 |
| | inclusive | 17 | 9.8 | 45.5 |

All 8 test reports, micro-averaged (only 15/9-19 A differs):

| system | official recall / precision | minimal | strict | inclusive |
|---|---|---|---|---|
| Agent (v2) | 79.6 / 89.9 | 79.6 / 90.0 | 79.5 / 89.8 | 79.6 / 90.1 |
| Conventional RAG | 58.8 / 83.3 | 58.8 / 83.5 | 58.7 / 83.3 | 58.8 / 83.6 |
| Direct LLM | 20.5 / 86.1 | 20.6 / 86.4 | 20.6 / 86.4 | 20.5 / 86.4 |

**What the rescore shows.**
- Overall, no variant moves any system by more than 0.3 points, and the
  ranking (agent, then RAG, then direct) is the same in every variant.
- On 15/9-19 A the label choice matters a lot, because the report has
  only 15 labels. The agent's precision there ranges from 38% to 55%.
- The strict reading lowers the agent's and RAG's precision, because both
  read the flowing pressures as reservoir pressure. The inclusive reading
  raises it, because both also read the flowing temperatures.
- The p.33 temperature helps every system a little. Direct found it in
  the text. The agent and RAG got credit for the same number from p.39,
  at the wrong page.

If Itoro wants to correct the labels, one of these variants could be
applied in a documented label revision. That would be a change to the
official test labels after the evaluation, so it would need its own note
and a rescore of all systems. The numbers above show what it would
change.

## Summary

Most of what looks bad about the agent on the test set comes from one
mismatch: the test reports write units in ways the frozen unit checker
doesn't recognise ("centipoises", "Gms/Cc", "Std cu ft/Std bbl", bare
"bar"), while the dev reports didn't. The checker then flags about half of
all correct values, and the agent spends its effort rewriting those unit
spellings into ones the checker accepts.

That one problem accounts for:
- 205 of its 206 "false fixes". Only one correct number was actually
  broken; all the others are the same unit in another spelling;
- most of its lower unit accuracy. Counted by meaning, all three systems
  get about 95% of units right;
- part of its detection rate. Leaving out values flagged only for their
  unit spelling, detection is 64% rather than 90%;
- three of the five runs that never submitted.

Counted by real harm, self-correction helps: on each seed it fixed 21–27
corrupted values while breaking at most one correct one. The ablation
without recovery is slightly negative. Its 22% "recovery" comes from the
agent checking values against the page text before it ran the checks.

The other weak spots are specific:
- a rotated table page that the page index never lists;
- a completion report where the labels and the systems disagree on test
  type;
- no rule that checks that CCE relative volumes rise steadily as pressure
  drops, so a mistyped 2.0664 passes;
- conflicting values were flagged or left alone, never escalated, as the
  eval prompt asks.

None of this changes the official results. It does say where the next
version would gain most: a wider unit vocabulary and rules that accept
the same unit in any spelling, before anything else.
