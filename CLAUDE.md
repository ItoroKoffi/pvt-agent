# pvt-agent

CSC 7700 (AI & LLM Development) graduate project by Itoro Koffi.

## Goal

An agentic RAG workflow that **extracts** PVT (pressure-volume-temperature)
properties from scanned 1968–84 reservoir fluid lab reports published on
Sodir FactPages, and **validates** them. Each value is stored with its unit
as printed, test type and conditions, and provenance (file, page, table,
raw snippet).

Validation means engineering checks: units, plausible ranges, pressure
trends, consistency between related values, and Standing / Vasquez-Beggs
correlations. When a check fails or a value is ambiguous, the agent searches
the report again, looks at another page, converts units, or asks the user.

The evaluation compares direct LLM extraction, conventional RAG and the
agent on hand-labeled reports. The metrics are value and unit accuracy,
completeness, provenance accuracy, anomaly detection and recovery success.
The approved proposal is `Itoro_Koffi_Proposal_CSC_7700.pdf`. It planned to
use Volve and NLOG reports; the data source is now Sodir FactPages.

Status: complete.
- **Built:** the data pipeline, the validation layer, the scorer, the
  agent (frozen at `agent-freeze-v2`, one crash fix `agent-freeze-v2-fix1`),
  the two baselines and the error-injection evaluation.
- **Labels:** the test labels are final (1,066 values).
- **Final evaluation:** done (`results/final/`), with a post-hoc error
  analysis (`docs/error_analysis.md`).
- **Presentation:** a demo (`demo/`) and slides (`docs/slides/`).
- **Overview for graders:** `README.md` and `docs/CODE_TOUR.md`.

## THE SPLIT RULE (read this first)

`data/splits.json` assigns every report to **dev** (3 reports) or
**test** (8 reports).

- Tune prompts, rules, thresholds and retrieval **only on dev reports**.
- **Never open test-report pages, OCR text or rendered images during
  development.** Don't print them, don't paste them into a prompt, and don't
  inspect them to debug. Whole-document scripts that show no content
  (triage counts, OCR) are fine.
- `PageStore` refuses test reports unless it is built with
  `allow_test=True`. Only the final evaluation run may pass that.
- Already happened once: pages 37–39 of the 15/9-19 A completion report
  (test) were read during data preparation to record `pvt_pages`. Don't
  tune anything on what those pages look like.

## THE FREEZE RULE

The agent was first frozen at git tag `agent-freeze-v1`, after three
confirmation runs per dev report that all submitted. One documented tuning
round on dev only followed ("Agent v2: why and what changed" in
`docs/findings.md`: rule R12, recovery priority, step budget 40). It ends
at tag **`agent-freeze-v2`**, the final agent. From this tag on, the
agent, its prompts, validation rules, thresholds and labeling conventions
**don't change**. The only exceptions are documented crash fixes, and each
one is listed in `docs/findings.md` under "Bug fixes after the freeze"; a fix to a frozen file is tagged `agent-freeze-v2-fixN` and listed in `labeling.CRASH_FIX_TAGS`.
The baselines are built against the frozen setup: the same extractor
model, extraction prompt and scorer.

## Layout

```
CLAUDE.md                 this file
pyproject.toml            package metadata; `pip install -e ".[dev]"`
.env / .env.example       OPENROUTER_API_KEY and model roles (.env is gitignored)
src/pvt_agent/
  schema.py               pydantic models: PVTValue, Provenance, ExtractionRecord, enums
  splits.py               reads data/splits.json; dev/test lookups
  pages.py                PageStore: per-page OCR text + rendered PNG (on demand)
  retrieval.py            page-level BM25 over OCR text (+ optional embeddings)
  llm.py                  OpenRouter client (openai SDK): chat, image messages, logging, retries
  labeling.py             double-read labels: Reader B prompt, compare, review sheet, finalize
  label_conventions.py    Itoro's labeling conventions -> pre-filled review answers
  eval/score.py           extracted record vs labels: value/unit/recall/precision/page, per property
  eval/perturb_eval.py    error injection: corrupted first readings -> detection, recovery, false fixes;
                          --no-recovery ablation; --baseline <run> for detection without recovery
  baselines/
    common.py             shared extractor call, multi-page replies, run folder, summary, CLI
    direct.py             direct LLM extraction: all OCR text in one call (chunked if too long)
    rag.py                conventional RAG: BM25 top-k pages per property group, images + OCR
  agent/
    state.py              WorkingRecord: values held in Python, changed only by tools, every change logged
    tools.py              Toolbox: page_index, search, read, extract_from_page, add/update/remove, run_checks, ...
    coverage.py           page index from OCR text: headings, table pages, PVT terms (coverage before submit)
    prompts.py            system, task and extraction prompts (state the label conventions)
    harness.py            tool-calling loop: step budget, cost cap, runs/<run_id>/trace.jsonl
  run.py                  CLI: python -m pvt_agent.run --report <id> --mode eval|interactive [--final]
  validation/
    units.py              printed units -> field units; gauge/absolute; Rs/Bo basis
    correlations.py       Standing, Vasquez-Beggs, Beggs-Robinson; DL->separator correction
    config.py             ALL validation thresholds (tune on dev only)
    rules.py              R1-R12 -> ValidationReport with suggested recovery actions
    ocr_match.py          R11: is a number in the page's OCR text (OCR-noise tolerant)
    synthetic.py          clean, physically consistent synthetic black-oil record
    perturb.py            error injectors (each names the rule that should catch it) + single-value corruptors
scripts/                  command-line data pipeline (see data/README.md)
  fetch_sodir_pvt.py      FactPages index + downloads -> data/index, data/raw
  pick_batch.py           rule-based report selection
  ocr_pdfs.py             OCRmyPDF -> data/ocr
  triage_pdfs.py          text/keyword triage -> data/index/triage_*.csv
  render_pages.py         page PNGs -> data/pages
  check_labels.py         validates data/labels/*.json, exports the JSON Schema
  llm_smoke_test.py       one text call + one image call
  label_page_index.py     OCR page index + PNG rendering for Reader A (--test after the freeze)
  reader_a_build.py       Reader A's compact transcription (labels/reader_a_src/) -> <id>.reader_a.json
  label_reader_b.py       Reader B (LABEL_CHECK_MODEL) on Reader A's pages (--test after the freeze)
  compare_labels.py       Reader A vs B -> data/labels/<id>.review.xlsx (conventions pre-filled,
                          Reader A's label questions left for Itoro)
  apply_label_decisions.py  Itoro's bulk decisions for the test review sheets
                          (data/labels/LABEL_DECISIONS_TEST.md; labels only)
  finalize_labels.py      agreed values + review answers -> data/labels/<id>.json
  final_eval.py           the final test-set evaluation (resumable; results/final/)
  r11_dev_rate.py         how often R11 fires on the dev labels (false-alarm rate)
  r12_dev_rate.py         the same for R12 (table consistency)
analysis/                 post-hoc error analysis of the final evaluation (read-only; reads runs/,
                          writes analysis/out/; see docs/error_analysis.md)
tests/                    pytest; data-dependent tests skip if data/ocr is missing
data/
  splits.json             dev/test split (in git)
  index/                  FactPages tables, picks, triage results (in git)
  labels/                 labels, one ExtractionRecord JSON per report (in git);
                          reader_a_src/ = Reader A's transcription of the test reports;
                          CONVENTIONS.md = how units/conditions are recorded;
                          LABEL_DECISIONS_TEST.md = Itoro's test-sheet decisions (labels only)
  raw/ ocr/ pages/        PDFs, OCR'd PDFs, PNGs (gitignored, rebuildable)
runs/                     LLM call logs (llm_calls.jsonl), gitignored
```

## Commands

```bash
source .venv/bin/activate          # Python 3.13 venv; package installed editable
pytest                             # all tests
python scripts/llm_smoke_test.py   # needs .env with key and both models
python -m pvt_agent.run --report 34/10-7 --mode eval   # one agent run on a dev report
python -m pvt_agent.baselines.direct --report 34/10-7 --final   # direct-extraction baseline
python -m pvt_agent.baselines.rag --report 34/10-7 --final      # conventional RAG baseline
python -m pvt_agent.eval.perturb_eval --report 6407/9-1 --final [--no-recovery | --baseline runs/<run>]
```

## Conventions

The code is read in a TA code review, so clarity comes first.

- **Type hints** on every function signature; `from __future__ import annotations`.
- **Docstrings** on every module, class and public function: what it does,
  its inputs and outputs, and any non-obvious behaviour.
- **Comments explain why**, not what: the domain reason (e.g. why DL values
  need a pressure), the OCR quirk being handled, or the trade-off made.
- Paths come from the project root (`Path(__file__).resolve().parents[...]`),
  never from the current directory.
- Page numbers are **1-based** everywhere (files, labels, provenance).
- A report is identified by its **report_id** = the PDF file stem, which is
  the same as the FactPages document name for all current reports.
- Units are stored **as printed** (`unit_as_printed`); conversion happens in
  validation, never during extraction.
- Every LLM call goes through `pvt_agent.llm.chat`, so it is logged and retried.
- Models: the extractor is `nvidia/nemotron-3.5-super-vl:free` in both
  development (DEV_EXTRACTOR_MODEL) and the final evaluation
  (EXTRACTOR_MODEL, `--final`, `llm.set_final_mode(True)`). Final mode never
  falls back to another model; a rate-limited call fails and counts as a
  failed extraction. Mistral Large was the planned final extractor and was
  dropped in tuning round 2 (runaway replies; docs/findings.md). AGENT_MODEL
  (`qwen/qwen3.8-flash`) runs the tool loop; LABEL_CHECK_MODEL is Reader B
  for labels and must differ from EXTRACTOR_MODEL. Each run's summary.json
  records the exact model ids. Reasoning effort is low by default;
  extractor calls are capped at 40k completion tokens.
- The key has a $25 course limit: every script that makes paid calls runs
  `llm.print_balance()` first.
- Keep dependencies small; heavy ones (PyTorch) go in optional extras.
- Commit after each completed step. Commit messages say what changed and why.

## Data notes

- Reports are 1968–84 typewritten scans (Core Lab, Flopetrol, etc.), OCR'd
  with Tesseract. Expect OCR noise such as `l`/`1` and `O`/`0` swaps,
  broken table columns and stray margin characters.
- Older reports name tests differently: "pressure-volume relations" /
  "relative volume" means a CCE, and "flash" is a separator test.
- The licence (NLOD 2.0) requires attribution: see `data/README.md`.
