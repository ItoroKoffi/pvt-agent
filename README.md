# PVT-Agent: self-correcting extraction of fluid properties from legacy lab reports

CSC 7700 (AI & LLM Development), Louisiana State University. Itoro Koffi.

PVT (pressure-volume-temperature) reports describe how a reservoir's oil
and gas behave: bubble-point pressure, solution gas-oil ratio (Rs),
formation volume factor (Bo), viscosity, density and more. Decades of them
exist only as scanned, typewritten lab reports. This project is an LLM
agent that **extracts** every value from such a report, with its unit as
printed, its test and conditions, and the page it came from. It then
**checks** each value against reservoir-engineering rules (units, ranges,
pressure trends, Standing and Vasquez-Beggs correlations). When a check
fails, it rereads that exact row on the page and fixes the value.

The agent is compared with two baselines that use the same extractor
model and the same scorer:
- **direct LLM extraction**, from the OCR text;
- **conventional RAG**, which retrieves pages with BM25.

The test set is 8 held-out reports with 1,066 labeled values.

## Results

Final test-set evaluation: 8 reports × 3 runs per system, micro-averaged
over 3,198 labeled values. Source: [`results/final/README.md`](results/final/README.md).

| System | Recall | Precision | Value acc. | Unit acc. | Page acc. | Submitted | Cost / run |
|---|---|---|---|---|---|---|---|
| **Agent** | **79.6** | **89.9** | 97.2 | 74.8 | 99.3 | 79.2% | $0.032 |
| Conventional RAG | 58.8 | 83.3 | 98.7 | 83.9 | 98.5 | 100% | $0 |
| Direct LLM (OCR text) | 20.5 | 86.1 | 92.4 | 87.3 | 98.0 | 91.7% | $0 |

**Error injection.** About 10% of the extractor's first readings were
corrupted on purpose, in five ways: a decimal shift, swapped digits, a
wrong unit, psig/psia, and the DL/corrected basis.
- **Recovery:** with recovery on, 42.5% of the recoverable errors ended
  fixed, against 21.8% with rereads blocked.
- **Detection:** the checks detected 89.9% of the corrupted values in
  the agent's record.
- **False fixes:** of the agent's 206 official false fixes, 205 are the
  same unit respelled (e.g. `centipoises` → `cP`); one correct number was
  actually broken.

**Unit accuracy.** The agent's lower unit score comes from a unit
vocabulary built on the dev reports. Counted by meaning rather than
spelling, all three systems get about 95% of units right (post-hoc).

More detail:
- [`docs/findings.md`](docs/findings.md): development log, the freeze,
  bug fixes after the freeze, and how the evaluation was run.
- [`docs/error_analysis.md`](docs/error_analysis.md): post-hoc error
  analysis, including label issues found after the evaluation.
- [`docs/CODE_TOUR.md`](docs/CODE_TOUR.md): a guided tour of the code.
- [`docs/slides/PVT_Agent_CSC7700.pptx`](docs/slides/PVT_Agent_CSC7700.pptx):
  the presentation.

## Install

Python 3.13. For OCR you also need the `ocrmypdf` and `tesseract`
command-line tools (macOS: `brew install ocrmypdf tesseract`).

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,report]"
cp .env.example .env        # then put your OpenRouter key in .env (never commit it)
pytest                      # 338 tests; data-dependent ones skip without data/ocr
```

The models are reached through [OpenRouter](https://openrouter.ai), and
their ids are set in `.env`:
- **extractor:** `nvidia/nemotron-3.5-super-vl:free`, a free model;
- **agent loop:** `qwen/qwen3.8-flash`, about $0.03 per report;
- **second label reader:** `google/gemini-4-argon`.

## Get the data

The reports come from [Sodir FactPages](https://factpages.sodir.no) and
are used under the **Norwegian Licence for Open Government Data (NLOD)
2.0**:

> Contains data under the Norwegian licence for Open Government data
> (NLOD) distributed by the Norwegian Offshore Directorate (Sodir).

The PDFs, OCR copies and page images are not in git. To re-download and
OCR the 11 reports:

```bash
python scripts/fetch_sodir_pvt.py --download @data/index/picks_batch1.txt
python scripts/fetch_sodir_pvt.py --download @data/index/picks_batch2.txt
python scripts/ocr_pdfs.py                       # data/raw -> data/ocr
```

Page images are rendered on demand (`scripts/render_pages.py` renders
them ahead of time). [`data/README.md`](data/README.md) covers the full
rebuild, the dev/test split and how the labels were made.

## Run

```bash
python -m pvt_agent.run --report 34/10-7 --mode eval                  # the agent on a dev report
python -m pvt_agent.baselines.direct --report 34/10-7 --final         # direct-extraction baseline
python -m pvt_agent.baselines.rag --report 34/10-7 --final            # conventional RAG baseline
python -m pvt_agent.eval.perturb_eval --report 6407/9-1 --final       # error injection on a dev report
```

Each run writes `runs/<run_id>/`: a trace of every step, the record, a
summary, and a score against the labels when one exists.

Test reports are locked: the code refuses them without `--allow-test`.
They were opened only for labeling and for the final evaluation:

```bash
python scripts/final_eval.py --phase all     # all 192 runs (resumable; hours, free-model quota)
python scripts/final_report.py               # tables, charts and README in results/final/
```

**Demo replay** (no model calls, works from a fresh clone):

```bash
python demo/replay.py --list
python demo/replay.py perturb-agent-20261108-200059 --compact --steps 18-21 --rules R2,R3,R7 --pause
```

[`demo/DEMO_SCRIPT.md`](demo/DEMO_SCRIPT.md) is the 4-minute walkthrough.

## Layout

```
src/pvt_agent/       the package
  agent/             tool-calling loop, tools, prompts, working record, page index
  validation/        unit parser, correlations, rules R1-R12, error injectors
  baselines/         direct extraction and conventional RAG
  eval/              scorer and error-injection evaluation
  pages.py, retrieval.py, llm.py, schema.py, labeling.py, splits.py, run.py
scripts/             data pipeline, labeling, final evaluation and report
data/                index tables, dev/test split, labels (PDFs, OCR, pages: not in git)
results/final/       the official results: tables, charts, every run's record and score
analysis/            post-hoc error analysis scripts (read-only)
demo/                replay tool, saved demo runs, transcripts, demo script
docs/                findings, error analysis, code tour, slides
tests/               pytest suite
```

## Integrity notes

- **Dev/test split:** prompts, rules and thresholds were tuned on the
  dev reports only. Test pages were opened only for labeling and the
  final evaluation.
- **Freeze:** the agent was frozen at git tag `agent-freeze-v2` before
  any test run. The one change after that is a documented crash fix,
  tagged `agent-freeze-v2-fix1` (see `docs/findings.md`, "Bug fixes after
  the freeze").
- **Labels:** double-read by two model families (Claude and Gemini) and
  adjudicated by the author. The two readers disagreed on no number in
  the test set. They are model-read labels with human adjudication, not
  fully manual labels.
