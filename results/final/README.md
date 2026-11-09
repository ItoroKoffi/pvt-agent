# Final test-set evaluation

Protocol `final-2026-11-07`, fixed by Itoro on 2026-11-07 before any system ran
on a test report. All runs are in final mode: the extractor is
`nvidia/nemotron-3.5-super-vl:free` for every system, with no fallback model (a call that stays
rate-limited is a failed extraction). The agent is the frozen
`agent-freeze-v2`, with one documented crash fix (`agent-freeze-v2-fix1`,
below); its tool loop runs on `qwen/qwen3.8-flash`. Commits of the runs:
`5048d9b`, `5278f88`, `a96b590`, `dc53beb` (each run's summary names its own). Runs listed in `manifest.jsonl`; their records, summaries
and error-injection files are in `runs/<job key>/`. Everything here is
rebuilt by `python scripts/final_report.py`.

The test set is the 8 reports in `data/splits.json` (split "test"),
1066 labeled values in all, double-read and adjudicated by Itoro
(`data/labels/`, `data/labels/LABEL_DECISIONS_TEST.md`).

## Run history

- **Daily quota.** The free extractor allows about 1,000 calls a day.
  It ran out during the injection phase on 2026-11-08: two agent runs on
  34/10-1 lost 5 and 8 extractor calls to HTTP 429. A lost call measures
  the quota, not the system, so a run that lost any call is not counted
  and was run again after the reset (`scripts/final_eval.py`, "Rate
  limits"). No clean run lost a call.
- **Crash fix.** Three rules-only injection jobs on the RAG records of
  34/10-3 crashed in R7: a corrupted value made a correlation input
  negative, which gave a complex number. One agent run
  (`inject/agent_norecovery/34_10_3/s7`) got the same error from one
  `run_checks` call. The fix (`docs/findings.md`, "Bug fixes after the
  freeze") leaves such estimates out and gives identical results on every
  input that didn't crash. All four affected runs were run again at the
  fix; the agent run's first attempt is marked invalid in the manifest.
  No other run hit the error.

## How a value is scored

Every record is scored again here with the frozen scorer
(`src/pvt_agent/eval/score.py`). A predicted value is paired with a
labeled value when the property, the test type and the pressure agree
(the pressure after unit conversion; reservoir conditions ignore the test
type). Then:

- **value**: of the paired values, the share with the right number
  (within 0.5% after conversion to field units).
- **unit**: of the paired values, the share whose unit text matches the
  label up to typography (case, spaces, dots, superscripts).
- **recall**: the share of labeled values that got a pair at all
  ("did the system find it").
- **correct recall**: the share of labeled values found *with* the right
  number: recall and value together.
- **precision**: the share of predicted values that got a pair. A second
  printing of an already-paired value (the same number in other units or
  on another page) is ignored, not counted against precision.
- **page**: of the paired values, the share citing the page the label is
  on (or one of the pages that print it again).

## Tables

**Main table** (`main_table.md`). One row per system and test report.
Each cell is the mean over the 3 runs, with the lowest and highest run in
brackets: a wide bracket means the system is not stable on that report.
*Submit rate* is the share of runs that ended properly: for the agent,
that it called submit; for the baselines, that they returned a record
with values. *Cost* is the paid model cost per run (the extractor is a
free model, so this is the agent's tool-loop model). *ask_user* is how
often the agent wanted to ask the user; in evaluation mode it can't ask,
so these are counted, not answered.

| system | report | runs | value | unit | recall | precision | page | submit rate | cost / run | ask_user |
|---|---|---|---|---|---|---|---|---|---|---|
| Agent (v2) | 15/9-19 A | 3 | 100.0 (100.0–100.0) | 92.6 (77.8–100.0) | 48.9 (40.0–60.0) | 46.8 (41.2–52.9) | 100.0 (100.0–100.0) | 100.0 | $0.029 ($0.026–$0.035) | 0.0 (0.0–0.0) |
| Agent (v2) | 2/11-6 S | 3 | 96.1 (92.1–98.1) | 44.9 (40.2–50.0) | 69.6 (55.5–78.8) | 92.6 (89.4–94.7) | 100.0 (100.0–100.0) | 0.0 | $0.032 ($0.017–$0.040) | 0.0 (0.0–0.0) |
| Agent (v2) | 2/4-3 | 3 | 99.3 (98.8–100.0) | 46.4 (40.7–54.9) | 76.0 (61.4–93.6) | 83.5 (76.1–92.9) | 99.4 (99.0–100.0) | 100.0 | $0.034 ($0.032–$0.037) | 0.0 (0.0–0.0) |
| Agent (v2) | 2/4-5 | 3 | 99.2 (97.7–100.0) | 60.0 (44.7–68.5) | 80.5 (65.9–97.8) | 86.2 (79.5–97.8) | 99.7 (99.2–100.0) | 66.7 | $0.033 ($0.028–$0.035) | 0.0 (0.0–0.0) |
| Agent (v2) | 34/10-1 | 3 | 96.5 (93.8–99.1) | 91.1 (82.8–95.8) | 74.5 (65.5–79.7) | 85.2 (82.9–86.6) | 97.5 (95.9–98.3) | 66.7 | $0.041 ($0.039–$0.045) | 0.0 (0.0–0.0) |
| Agent (v2) | 34/10-3 | 3 | 100.0 (100.0–100.0) | 69.1 (64.5–71.8) | 85.5 (85.5–85.5) | 94.9 (94.7–95.4) | 99.7 (99.2–100.0) | 100.0 | $0.024 ($0.018–$0.029) | 0.0 (0.0–0.0) |
| Agent (v2) | 7/12-6 | 3 | 92.1 (90.0–96.0) | 95.1 (86.6–99.5) | 79.6 (56.3–91.9) | 94.8 (93.6–96.9) | 98.4 (95.2–100.0) | 100.0 | $0.030 ($0.023–$0.041) | 0.0 (0.0–0.0) |
| Agent (v2) | 7/8-3 | 3 | 99.7 (99.2–100.0) | 100.0 (100.0–100.0) | 96.5 (96.0–97.6) | 94.8 (92.2–96.7) | 100.0 (100.0–100.0) | 100.0 | $0.032 ($0.024–$0.036) | 0.0 (0.0–0.0) |
| Conventional RAG | 15/9-19 A | 3 | 95.8 (87.5–100.0) | 76.9 (75.0–77.8) | 57.8 (53.3–60.0) | 45.8 (42.9–47.4) | 100.0 (100.0–100.0) | 100.0 | $0.000 ($0.000–$0.000) | 0.0 (0.0–0.0) |
| Conventional RAG | 2/11-6 S | 3 | 91.3 (81.1–96.4) | 86.0 (80.0–98.1) | 39.7 (38.7–40.1) | 90.6 (89.8–91.7) | 98.8 (98.2–100.0) | 100.0 | $0.000 ($0.000–$0.000) | 0.0 (0.0–0.0) |
| Conventional RAG | 2/4-3 | 3 | 100.0 (100.0–100.0) | 73.1 (64.5–87.2) | 73.1 (61.4–81.4) | 77.8 (75.5–79.9) | 99.6 (98.8–100.0) | 100.0 | $0.000 ($0.000–$0.000) | 0.0 (0.0–0.0) |
| Conventional RAG | 2/4-5 | 3 | 100.0 (100.0–100.0) | 84.5 (80.0–87.5) | 48.9 (47.4–51.9) | 85.4 (84.3–86.5) | 98.0 (97.1–98.4) | 100.0 | $0.000 ($0.000–$0.000) | 0.0 (0.0–0.0) |
| Conventional RAG | 34/10-1 | 3 | 89.6 (83.3–97.6) | 83.0 (76.0–94.0) | 29.7 (16.2–56.1) | 41.2 (32.1–55.3) | 80.7 (70.8–95.2) | 100.0 | $0.000 ($0.000–$0.000) | 0.0 (0.0–0.0) |
| Conventional RAG | 34/10-3 | 3 | 100.0 (100.0–100.0) | 64.0 (49.6–82.4) | 89.0 (86.2–93.1) | 96.1 (94.0–98.4) | 100.0 (100.0–100.0) | 100.0 | $0.000 ($0.000–$0.000) | 0.0 (0.0–0.0) |
| Conventional RAG | 7/12-6 | 3 | 100.0 (100.0–100.0) | 100.0 (100.0–100.0) | 46.2 (45.5–47.3) | 97.8 (97.1–98.1) | 98.7 (98.0–99.0) | 100.0 | $0.000 ($0.000–$0.000) | 0.0 (0.0–0.0) |
| Conventional RAG | 7/8-3 | 3 | 100.0 (100.0–100.0) | 100.0 (100.0–100.0) | 96.2 (93.5–97.6) | 94.5 (93.5–96.0) | 100.0 (100.0–100.0) | 100.0 | $0.000 ($0.000–$0.000) | 0.0 (0.0–0.0) |
| Direct LLM (OCR text) | 15/9-19 A | 3 | 100.0 | 100.0 | 6.7 (0.0–20.0) | 15.0 (0.0–30.0) | 100.0 | 66.7 | $0.000 ($0.000–$0.000) | 0.0 (0.0–0.0) |
| Direct LLM (OCR text) | 2/11-6 S | 3 | 80.4 (71.4–85.7) | 72.6 (39.3–92.9) | 22.1 (5.1–40.9) | 73.4 (63.6–84.8) | 91.1 (85.7–98.2) | 100.0 | $0.000 ($0.000–$0.000) | 0.0 (0.0–0.0) |
| Direct LLM (OCR text) | 2/4-3 | 3 | 66.7 (0.0–100.0) | 66.7 (0.0–100.0) | 6.0 (0.7–16.4) | 41.2 (11.1–100.0) | 98.6 (95.7–100.0) | 100.0 | $0.000 ($0.000–$0.000) | 0.0 (0.0–0.0) |
| Direct LLM (OCR text) | 2/4-5 | 3 | 63.3 (40.0–100.0) | 24.4 (0.0–40.0) | 3.0 (0.7–4.4) | 57.4 (50.0–66.7) | 100.0 (100.0–100.0) | 100.0 | $0.000 ($0.000–$0.000) | 0.0 (0.0–0.0) |
| Direct LLM (OCR text) | 34/10-1 | 3 | 100.0 | 100.0 | 3.2 (0.0–9.5) | 50.0 (0.0–100.0) | 100.0 | 66.7 | $0.000 ($0.000–$0.000) | 0.0 (0.0–0.0) |
| Direct LLM (OCR text) | 34/10-3 | 3 | 90.7 (75.0–100.0) | 67.5 (54.4–85.7) | 19.1 (4.8–46.9) | 88.2 (87.5–88.9) | 94.7 (85.7–100.0) | 100.0 | $0.000 ($0.000–$0.000) | 0.0 (0.0–0.0) |
| Direct LLM (OCR text) | 7/12-6 | 3 | 98.2 (97.1–100.0) | 99.5 (98.6–100.0) | 56.2 (51.8–62.6) | 96.7 (95.2–97.6) | 98.8 (97.1–100.0) | 100.0 | $0.000 ($0.000–$0.000) | 0.0 (0.0–0.0) |
| Direct LLM (OCR text) | 7/8-3 | 3 | 74.1 (61.1–100.0) | 100.0 (100.0–100.0) | 14.5 (14.5–14.5) | 81.8 (81.8–81.8) | 100.0 (100.0–100.0) | 100.0 | $0.000 ($0.000–$0.000) | 0.0 (0.0–0.0) |


**Overall** (`overall.md`). One row per system. The counts of all runs
and reports are added up first and the ratios taken once
(micro-average), so a report with many values weighs more than a small
one. *Ignored restatements* are predicted values that only repeat a value
already paired. *Failed extractor calls* are baseline calls that returned
nothing usable.

| system | runs | gold values | predicted | matched | ignored restatements | value | unit | recall | precision | page | correct recall | submit rate | mean cost / run | ask_user total | failed extractor calls |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Agent (v2) | 24 | 3198 | 2830 | 2545 | 43 | 97.2 | 74.8 | 79.6 | 89.9 | 99.3 | 77.3 | 79.2 | $0.032 | 0 | 0 |
| Conventional RAG | 24 | 3198 | 2255 | 1879 | 47 | 98.7 | 83.9 | 58.8 | 83.3 | 98.5 | 58.0 | 100.0 | $0.000 | 0 | 3 |
| Direct LLM (OCR text) | 24 | 3198 | 762 | 656 | 34 | 92.4 | 87.3 | 20.5 | 86.1 | 98.0 | 18.9 | 91.7 | $0.000 | 0 | 37 |


**Per-property recall** (`per_property_recall.md`). Recall and correct
recall per property, all runs of a system pooled. *Labeled values* is
how many labeled values of that property the 8 test reports have.

| property | labeled values | Agent (v2) recall | Conventional RAG recall | Direct LLM (OCR text) recall | Agent (v2) correct recall | Conventional RAG correct recall | Direct LLM (OCR text) correct recall |
|---|---|---|---|---|---|---|---|
| relative_volume | 231 | 98.7 | 71.1 | 41.8 | 98.3 | 71.1 | 41.6 |
| oil_viscosity | 148 | 77.0 | 59.9 | 36.5 | 77.0 | 59.9 | 33.1 |
| solution_gor | 144 | 75.9 | 53.2 | 3.2 | 74.3 | 52.1 | 3.0 |
| oil_fvf | 131 | 70.2 | 31.8 | 3.1 | 70.2 | 31.3 | 3.1 |
| oil_density | 112 | 83.6 | 51.5 | 5.7 | 83.6 | 51.5 | 5.7 |
| gas_gravity | 102 | 80.4 | 68.6 | 7.2 | 73.2 | 67.6 | 5.9 |
| gas_z_factor | 64 | 91.1 | 75.0 | 3.6 | 89.1 | 75.0 | 1.6 |
| oil_compressibility | 47 | 22.7 | 54.6 | 35.5 | 18.4 | 46.8 | 20.6 |
| bubble_point_pressure | 27 | 77.8 | 82.7 | 60.5 | 72.8 | 80.2 | 60.5 |
| gas_fvf | 23 | 68.1 | 34.8 | 0.0 | 34.8 | 34.8 | 0.0 |
| stock_tank_api_or_density | 16 | 41.7 | 50.0 | 4.2 | 41.7 | 50.0 | 4.2 |
| reservoir_temperature | 11 | 75.8 | 87.9 | 51.5 | 72.7 | 87.9 | 48.5 |
| reservoir_pressure | 10 | 86.7 | 56.7 | 40.0 | 80.0 | 53.3 | 33.3 |


**Error injection** (`injection.md`, `injection_summary.md`). Each
system's extraction was corrupted on purpose, the same way for every
system (a seeded share of values, about 10%), with five corruption types:
a decimal shifted, two digits swapped, a wrong unit, psig and psia mixed
up, and differential-liberation values given the separator-corrected
basis. For the agent only the first reading of a page is corrupted, so it
can fix an error the way it would fix a real misread: by reading again.

- *corruptions*: values corrupted; *in the record*: of those, how many
  were in the record when the checks ran.
- *detection rate*: of the corrupted values in the record, the share some
  validation check named (a warning or an error) while it was wrong.
- *recovery rate* (agent only): of the corrupted values whose true
  reading matches a label, the share that is correct in the final record.
  The baselines have no recovery step: for them only detection is
  measured, by running the same checks once on their corrupted records.
- *Agent, no recovery* is the same agent with rereads and fixes of
  flagged values blocked: the checks still flag, but nothing is fixed.
  The gap between the two agent rows is what self-correction adds.

The summary table gives the realised share of corrupted values (mean and
range over runs), how often the checks named a value that was *not*
corrupted (their false-alarm share), and the agent's false fixes: correct
values it changed or removed so that they ended up wrong.

| corruption type | system | corruptions | in the record | detected | detection rate | recoverable | recovered | recovery rate |
|---|---|---|---|---|---|---|---|---|
| decimal_shift | Agent, with recovery | 55 | 44 | 40 | 90.9 | 30 | 12 | 40.0 |
| decimal_shift | Agent, no recovery | 27 | 27 | 21 | 77.8 | 15 | 4 | 26.7 |
| decimal_shift | RAG record + rules | 172 | 172 | 160 | 93.0 | – | – | – |
| decimal_shift | Direct record + rules | 51 | 51 | 43 | 84.3 | – | – | – |
| digit_swap | Agent, with recovery | 60 | 46 | 43 | 93.5 | 36 | 14 | 38.9 |
| digit_swap | Agent, no recovery | 37 | 35 | 33 | 94.3 | 20 | 1 | 5.0 |
| digit_swap | RAG record + rules | 152 | 152 | 148 | 97.4 | – | – | – |
| digit_swap | Direct record + rules | 41 | 41 | 33 | 80.5 | – | – | – |
| dl_corrected_mixup | Agent, with recovery | 21 | 15 | 12 | 80.0 | 10 | 4 | 40.0 |
| dl_corrected_mixup | Agent, no recovery | 12 | 12 | 8 | 66.7 | 6 | 0 | 0.0 |
| dl_corrected_mixup | RAG record + rules | 38 | 38 | 32 | 84.2 | – | – | – |
| dl_corrected_mixup | Direct record + rules | 3 | 3 | 2 | 66.7 | – | – | – |
| gauge_absolute_mixup | Agent, with recovery | 25 | 23 | 22 | 95.7 | 23 | 13 | 56.5 |
| gauge_absolute_mixup | Agent, no recovery | 11 | 11 | 5 | 45.5 | 11 | 6 | 54.5 |
| gauge_absolute_mixup | RAG record + rules | 72 | 72 | 71 | 98.6 | – | – | – |
| gauge_absolute_mixup | Direct record + rules | 40 | 40 | 36 | 90.0 | – | – | – |
| unit_swap | Agent, with recovery | 24 | 20 | 16 | 80.0 | 14 | 5 | 35.7 |
| unit_swap | Agent, no recovery | 8 | 6 | 6 | 100.0 | 3 | 1 | 33.3 |
| unit_swap | RAG record + rules | 54 | 54 | 54 | 100.0 | – | – | – |
| unit_swap | Direct record + rules | 7 | 7 | 7 | 100.0 | – | – | – |
| all types | Agent, with recovery | 185 | 148 | 133 | 89.9 | 113 | 48 | 42.5 |
| all types | Agent, no recovery | 95 | 91 | 73 | 80.2 | 55 | 12 | 21.8 |
| all types | RAG record + rules | 488 | 488 | 465 | 95.3 | – | – | – |
| all types | Direct record + rules | 142 | 142 | 121 | 85.2 | – | – | – |

| system | runs | realised share | clean values named by a check | false fixes / correct values |
|---|---|---|---|---|
| Agent, with recovery | 16 | 10.3 (5.9–17.4) | 52.0 | 206 / 1099 |
| Agent, no recovery | 8 | 10.2 (7.9–16.2) | 52.4 | 13 / 565 |
| RAG record + rules | 48 | 10.6 (4.8–19.1) | 49.3 | – |
| Direct record + rules | 48 | 9.3 (0.0–35.7) | 36.1 | – |


## Charts (`charts/`)

- `charts/recall_precision_by_system.png`
- `charts/recall_by_report.png`
- `charts/recovery_with_without.png`
- `charts/recall_by_property.png`
