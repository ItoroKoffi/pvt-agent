# Code tour

A guide to the code for the in-person review. It assumes no prior
knowledge of this project, or of how Python projects are laid out.

**How the repository is organised.**
- The reusable code is a Python *package* in `src/pvt_agent/`, installed
  with `pip install -e .`. Any script can then `import pvt_agent`.
- `scripts/` holds command-line programs that use the package.
- `tests/` holds the automated tests (`pytest`).
- Every function has type hints and a docstring. Comments explain *why*
  something is done, not *what* it does.

## The pipeline

```
 scanned PDF  (Sodir FactPages, 1968-1998)
     |
     v
 OCR text + page images        scripts/ocr_pdfs.py, pages.py
     |
     v
 page index                    agent/coverage.py      which pages hold tables, and their headings
     |
     v
 agent loop                    agent/harness.py + agent/tools.py
   find ---> extract ---> check ---> recover ---> submit
   (index,    (vision      (rules     (targeted    (checks run
    search,    model reads  R1-R12)    reread,      again; errors
    OCR text)  one page)               fix by id)   need a flag)
     |
     v
 validated record              schema.py   value, unit as printed, test, conditions, page
     |
     v
 scorer                        eval/score.py   against the hand labels in data/labels/
```

**One run, step by step.** Typing
`python -m pvt_agent.run --report 34/10-7 --mode eval` does this:
1. `run.py` checks the report is allowed (dev, or test with `--allow-test`).
2. It calls `harness.run_agent`.
3. The harness gives the agent model a list of tools and loops. Each step
   is one model call, and the model's tool calls are run by `Toolbox`.
4. Every value lives in a `WorkingRecord` in Python, not in the model's
   memory. The model adds and fixes values by id.
5. When the model calls `submit`, the checks run again. Errors without an
   "unresolved" flag send the agent back to work.
6. Everything is written to `runs/<run_id>/`. Finally `score.score`
   compares the record with the labels.

## The package, module by module

Line numbers are approximate; search for the name.

### `schema.py`: the data model
- **What:** the shape of the data. A `PVTValue` holds the property, the
  number, the unit exactly as printed, the test type (CCE, DL, SEPARATOR,
  ...), the pressure and temperature, the basis text and a `Provenance`
  (file, page, table, the raw snippet). An `ExtractionRecord` is a list
  of these for one report.
- **Point at:** `class PVTValue`, `class Provenance`.
- **Why:** pydantic models validate every value at the moment it is
  created. The agent, both baselines, the labels and the scorer all use
  this one format, so they can be compared directly.

### `splits.py` and `paths.py`: dev/test split and folders
- **What:** `load_splits()` reads `data/splits.json`, which says whether
  each report is dev or test. `SplitViolationError` is raised when code
  touches a test report it shouldn't. `paths.py` builds every folder path
  from the project root.
- **Why:** keeping test reports out of development is enforced in code,
  not just promised.

### `pages.py`: page text and images
- **What:** `PageStore` gives the OCR text of a page and its PNG image,
  rendering the image the first time it's needed.
- **Point at:** `class PageStore`, and its `allow_test` argument.
- **Why:** the one door to report content. It refuses test reports unless
  it is built with `allow_test=True`, which only the labeling scripts and
  the final evaluation pass.

### `retrieval.py`: BM25 search over pages
- **What:** `Retriever` ranks pages for a query with BM25, a classic
  keyword-search score. It maps OCR look-alike letters inside numbers
  (`l` for `1`, `O` for `0`), and expands test names with the older names
  the reports use (e.g. "relative volume" for CCE).
- **Why:** the agent's `search_report` tool and the RAG baseline both use
  it.

### `llm.py`: every model call
- **What:** `chat(...)` sends one request through OpenRouter (with the
  `openai` SDK). It retries rate limits and server errors with backoff,
  and logs each call (model, tokens, cost) to `runs/llm_calls.jsonl`.
  `image_message()` attaches a page image. `set_final_mode(True)` locks
  the extractor model and turns off any fallback model.
  `print_balance()` shows how much of the $25 budget is left.
- **Why:** one place for retries, logging and cost. CLAUDE.md requires
  every LLM call to go through it.

### `agent/coverage.py`: the page index
- **What:** `index_pages()` looks at each page's OCR text. It finds table
  pages, their headings and the PVT terms on them (bubble point, Bo, Rs,
  viscosity, ...).
- **Why:** the agent can't submit while table pages are still "todo", so
  it can't stop after the first easy table. (Known gap: a rotated page,
  whose OCR text is garbled, never gets in.)

### `agent/state.py`: the working record
- **What:** `WorkingRecord` holds the values found so far, by id (`v1`,
  `v2`, ...). Each add, update and remove is logged as a `Change` with a
  reason. Only some fields are editable.
- **Point at:** `class WorkingRecord`, `EDITABLE_FIELDS`.
- **Why:** the model never retypes a number, which is where LLMs make
  copy errors. It moves values from the extractor into the record and
  fixes them by id. Every change can be traced.

### `agent/tools.py`: what the agent can do
- **What:** `Toolbox` has one `tool_...` method per tool:
  - find: `page_index`, `search_report`, `read_page_text`, `skip_page`;
  - extract: `extract_from_page`, `add_values`, `list_values`;
  - fix: `update_value`, `remove_value`;
  - check: `run_checks`, `convert_units`, `correlation_estimate`,
    `correct_dl_to_separator`;
  - finish: `ask_user`, `submit`.
- **Point at:**
  - `tool_extract_from_page`: the vision call. With a `target` it rereads
    one row; rereads are capped per page.
  - `tool_run_checks`: shows the agent at most 40 findings.
  - `tool_submit`: refuses unflagged errors.
- **Why:** the tools are the agent's only way to act, so every limit
  (rereads, coverage, submit) is enforced in code.

### `agent/prompts.py`: what the model is told
- **What:** `SYSTEM_PROMPT` (the job, the tools, the labeling
  conventions), `TASK_PROMPT`, `EXTRACTION_PROMPT` (for the vision
  model), and `OCR_HINT`.
- **Why:** all the instructions in one file, frozen with the rest of the
  agent.

### `agent/harness.py`: the loop
- **What:** `run_agent(...)` is a plain loop: call the model, run its
  tool calls, append the results, repeat. It stops when a submit is
  accepted, at the 40-step budget, or at the $0.50 cost cap. At the
  budget it forces one submit. It writes `trace.jsonl`, `record.json` and
  `summary.json`. Old tool results are shortened to one line
  ("compaction") to keep prompts small.
- **Point at:** `run_agent`, `RunConfig`.
- **Why:** about 250 readable lines instead of a framework. Every step is
  visible in the trace.

### `run.py`: the command line
- **What:** `python -m pvt_agent.run --report <id> --mode eval|interactive
  [--final] [--allow-test]`. It runs the agent and prints the score.

### `validation/units.py`: printed units to field units
- **What:** `parse_unit()` turns printed text ("BARG", "Gms/Cc",
  "SCF/STB") into a known unit with a conversion to field units.
  `convert()` converts a value. It tells psig from psia, notes when a
  bare "psi" is ambiguous, and reads the Rs/Bo basis (per residual-oil or
  per stock-tank barrel).
- **Why:** units are stored as printed and converted only here, during
  checking, never during extraction. (Its vocabulary came from the dev
  reports; that turned out to be the main weakness on test.)

### `validation/correlations.py`: engineering estimates
- **What:** Standing (1947) and Vasquez-Beggs (1980) estimates of bubble
  point, Rs and Bo, plus Beggs-Robinson viscosity. Each returns an
  `Estimate` that notes any input outside the correlation's data range.
- **Point at:** `standing_pb`, `vb_pb`.
- **Why:** an independent physical check of a reported number. R7 and R8
  use them.

### `validation/config.py`: thresholds
- **What:** every threshold the rules use (ranges, tolerances, ratios) in
  one `Thresholds` class.
- **Why:** they were tuned on dev only, and are easy to inspect in one
  place.

### `validation/rules.py`: the twelve checks
- **What:** `run_checks(record)` runs R1–R12 and returns findings. Each
  finding has a severity, a message, the values it names and a suggested
  recovery action.
  - R1 units; R2 ranges; R3 DL trends; R4 CCE relative volume;
  - R5 bubble point vs reservoir pressure; R6 internal consistency;
  - R7 decimal shift; R8 correlation plausibility; R9 conflicting
    duplicates;
  - R10 Rs/Bo basis; R11 OCR cross-check; R12 table consistency.
- **Point at:** `run_checks` (near the end), `r3_dl_trends`,
  `r12_table_consistency`.
- **Why:** this is the "engineering knowledge" the project adds.

### `validation/ocr_match.py`: is a number on the page?
- **What:** `appears_in(x, text)` tests whether a value read from the
  image also appears in the page's OCR text, allowing for OCR noise. R11
  uses it.

### `validation/synthetic.py` and `validation/perturb.py`: test material
- **What:** `clean_black_oil_record()` builds a physically consistent
  made-up record. `perturb.py` has error injectors, each naming the rule
  that should catch it.
- **Why:** the rules are tested on synthetic data, not on report pages
  (`tests/test_rules.py`).

### `eval/score.py`: the scorer
- **What:** `score(pred, gold)` pairs predicted and labeled values by
  property, test type and pressure (after unit conversion). It then
  counts:
  - value accuracy (within 0.5%);
  - unit accuracy (unit text equal up to typography);
  - recall, precision and page accuracy.

  A second printing of an already-matched value is ignored, not counted
  as an error.
- **Point at:** `score`, `value_matches`, `can_match`.
- **Why:** one scorer for all three systems. Its two rules were fixed
  before any test run.

### `eval/perturb_eval.py`: error injection
- **What:** `CorruptingToolbox` corrupts about 10% of the first readings
  of each page, picked by a seeded hash. A reread returns the true
  reading, so the agent can recover by looking again. `--no-recovery`
  blocks rereads and changes to flagged values. `--baseline` corrupts a
  baseline's record and runs the rules once. `agent_metrics` computes
  detection, recovery and false fixes.
- **Why:** it measures self-correction, which clean runs can't show.

### `baselines/`: direct extraction and conventional RAG
- **What:**
  - `direct.py`: `run_direct` sends the report's OCR text to the
    extractor in chunks.
  - `rag.py`: `run_rag` retrieves the top pages per group of properties
    with BM25 and sends their images and OCR text.
  - `common.py`: the shared extractor call and the run folder.
- **Why:** fair comparisons, with the same extractor model, prompt and
  scorer as the agent.

### `labeling.py` and `label_conventions.py`: the labels
- **What:**
  - `compare()` lines up Reader A's and Reader B's labels and finds the
    disagreements.
  - `finalize()` applies the adjudicated answers.
  - `check_frozen()` refuses test labeling (and the final evaluation)
    unless the agent matches the freeze tag.
  - `label_conventions.prefill()` pre-answers review rows that a written
    convention already decides.
- **Why:** labels made by a documented, repeatable process.

## Scripts and other folders
- **`scripts/`:**
  - data: `fetch_sodir_pvt.py`, `ocr_pdfs.py`, `render_pages.py`;
  - labels: `label_reader_b.py`, `compare_labels.py`,
    `finalize_labels.py`, `check_labels.py`;
  - final evaluation: `final_eval.py` (resumable, 192 runs) and
    `final_report.py` (tables, charts).
- **`results/final/`:** the official results, with every run's record,
  summary and score.
- **`analysis/`:** post-hoc error analysis. It replays the agent's
  traces and changes nothing.
- **`demo/`:** `replay.py` shows a saved run step by step, without
  calling any model.
- **`tests/`:** 338 tests for units, correlations, rules, scorer,
  labeling, tools and harness. They use synthetic data or stub models.

## Questions a TA is likely to ask

**1. Why a custom harness instead of LangChain?**
The loop is about 250 lines (`agent/harness.py`) that anyone can read
top to bottom, and every step lands in a trace file. I needed exact
control over the step budget, the cost cap, compaction and forced submit,
and a framework would have hidden those. It also keeps the dependencies
small: the only model library is the `openai` SDK.

**2. How did you avoid test leakage?**
`data/splits.json` fixes 3 dev and 8 test reports. `PageStore` refuses
test reports unless it is built with `allow_test=True`, which only the
labeling scripts and the final evaluation pass. Prompts, rules and
thresholds were tuned on dev only. The one known exception is documented
in CLAUDE.md: three pages of one test report were read during data
preparation, only to find where its data was.

**3. Why both OCR and a vision model?**
OCR text is cheap and searchable: the page index, BM25 search and R11
all use it. But Tesseract scrambles table columns and swaps `l`/`1` and
`O`/`0`. So the numbers are read by a vision model from the page image,
with the OCR text as a hint, and R11 compares the two.

**4. How were the labels made?**
Two readers from different model families labeled every test page:
Reader A was Claude, reading the page images, and Reader B was Gemini.
`compare_labels.py` lined them up, with my written conventions
pre-filled, and I adjudicated the 374 review rows. The readers never
disagreed on a number in the test set; the disagreements were units,
test types and what counts as a value.

**5. What does R12 do?**
It checks consistency within one table (same page and table label). It
flags a value whose unit or Rs/Bo basis differs from the majority of that
property's values, or a row whose pressure unit differs from the rest of
the table. It was added in the one tuning round on dev, because a single
psig/psia swap on a row pressure was caught by no other rule.

**6. How did the freeze work?**
After three confirmation runs per dev report, the agent was tagged
`agent-freeze-v1`. One documented tuning round followed, ending at
`agent-freeze-v2`. From then on, `check_frozen()` compares the agent,
rule and convention files with the tag and refuses to run if they
differ. A crash found during the evaluation was fixed, tagged
`agent-freeze-v2-fix1`, listed in `CRASH_FIX_TAGS`, and every affected
run was redone.

**7. Why store units "as printed"?**
So every value can be checked against the page exactly as the lab wrote
it, and nothing is lost in a silent conversion. Conversion happens only
in validation (`units.py`). The cost: an unfamiliar spelling like
"centipoises" looks like an error to R1, which was the main weakness on
the test set.

**8. What happens when a check fails?**
The finding names the value and suggests an action: reread the page,
search another section, convert units, or compare with a correlation.
The agent can reread just that row (`extract_from_page` with a target),
fix the value by id, or flag it "unresolved: why". `submit` refuses
errors that are neither fixed nor flagged.

**9. How is a value scored?**
A predicted value is paired with a label of the same property, test type
and pressure (after unit conversion). The value counts as right within
0.5% after conversion; the unit counts as right if the text matches up to
typography. Recall is the share of labels found, precision the share of
predictions that match a label, and page accuracy the share citing the
right page.

**10. How does error injection work?**
`CorruptingToolbox` corrupts about 10% of first readings, chosen by a
seeded hash so every system gets the same corruptions. A reread returns
the true reading, as looking again at a real page would. Comparing runs
with and without recovery shows what self-correction adds:
- **with recovery:** 42.5% of the recoverable errors ended fixed;
- **without recovery:** 21.8%.

**11. Why is the agent's unit accuracy the lowest?**
R1's unit vocabulary was built from the three dev reports, and the test
reports spell units differently. The agent rewrote those spellings to
satisfy the checker, and units are scored as printed. Counted by meaning,
all three systems get about 95% of units right (`docs/error_analysis.md`,
section 4).

**12. Which models, and what did it cost?**
- **extractor:** `nvidia/nemotron-3.5-super-vl:free`, which is free;
- **agent loop:** `qwen/qwen3.8-flash`, about $0.03 per report;
- **second label reader:** `google/gemini-4-argon`.

The final evaluation's 192 runs cost $1.61, and the whole project $7.85
of the $25 course key.

**13. Does the agent ever ask the user?**
No. In evaluation mode the prompt says nobody is there and to record
doubts as flags. In one interactive run with a person available, it
still asked nothing: it settled doubts with flags. One of those flags was
a correct explanation of an R4 finding (`demo/DEMO_SCRIPT.md`).

**14. How reproducible is this?**
Temperature is 0, the corruptions are seeded, and each run saves its full
trace, record and summary, stamped with the commit hash. LLM output still
varies between runs, so each system ran 3 times per report and the tables
show the range. `results/final/` keeps every run's record, and
`demo/replay.py` replays saved traces without calling a model.

**15. What would you do next?**
- Keep the printed unit untouched, add a separate normalized unit, and
  build the unit vocabulary from many real reports.
- Detect rotated pages before indexing.
- Reread key values with a second model family, so shared misreads get
  caught.
- Make fully manual labels for a stricter evaluation.
