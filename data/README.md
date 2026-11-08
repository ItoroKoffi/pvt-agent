# Data

## Source and licence

The wellbore document index and the PVT report PDFs come from
**Sodir FactPages** (Sokkeldirektoratet / Norwegian Offshore Directorate),
<https://factpages.sodir.no>.

They are used under the **Norwegian Licence for Open Government Data
(NLOD) 2.0**: <https://data.norge.no/nlod/en/2.0>.

Attribution, as NLOD 2.0 requires:

> Contains data under the Norwegian licence for Open Government data (NLOD)
> distributed by the Norwegian Offshore Directorate (Sodir).

The reports themselves were written by the operators and labs named in
each document and filed with the directorate. Sodir distributes them.

## Layout

| Path | Contents | In git? |
|---|---|---|
| `index/sodir_wellbore_documents.csv` | Full FactPages wellbore documents index (`wellbore_document` table view) | yes |
| `index/sodir_wellbore_exploration.csv` | FactPages exploration wellbore table (`wellbore_exploration_all`): fluid content, field, entry year | yes |
| `index/sodir_pvt_candidates.csv` | Index rows whose document name matches PVT, fluid analysis, bottom hole sample, recombin, or reservoir fluid (case-insensitive) | yes |
| `index/picks_batch1.txt` | Batch 1 document names (9 oil + 1 gas-condensate test case) | yes |
| `index/triage_batch1.csv` | Text-layer triage of the original batch 1 PDFs | yes |
| `index/triage_batch1_ocr.csv` | Same triage after OCR | yes |
| `index/picks_batch2.txt` | Batch 2: the 15/9-19 A completion report (1997, Volve, oil) | yes |
| `index/triage_batch2_ocr.csv`, `index/triage_batch2_ocr_pages.csv` | Batch 2 triage, whole document and per page | yes |
| `splits.json` | Dev / test split (see below) | yes |
| `labels/` | Hand labels, one `ExtractionRecord` JSON per report; see `labels/README.md` | yes |
| `raw/*.pdf` | Downloaded PVT reports, as filed | no (`.gitignore`) |
| `raw/MANIFEST.csv` | One row per downloaded PDF: wellbore, document name, URL, size in bytes, SHA-256, download date | no (inside `raw/`) |
| `ocr/*.pdf` | Searchable copies of `raw/`, same file names (OCRmyPDF, `--skip-text`) | no |
| `pages/<file_stem>/page_<n>.png` | Page images at 200 DPI for vision-based extraction | no |

## Rebuilding

Everything not in git can be rebuilt from the files that are:

```bash
python scripts/fetch_sodir_pvt.py
```

```bash
python scripts/pick_batch.py --n-oil 9 --gas-test 1 --check data/index/picks_batch1.txt
```

```bash
python scripts/fetch_sodir_pvt.py --download @data/index/picks_batch1.txt
```

```bash
python scripts/fetch_sodir_pvt.py --download @data/index/picks_batch2.txt
```

```bash
python scripts/ocr_pdfs.py
```

```bash
python scripts/triage_pdfs.py data/ocr --picks data/index/picks_batch1.txt --out data/index/triage_batch1_ocr.csv
```

Re-running the first command refreshes the index and wellbore tables from
FactPages, which can change over time. Check the SHA-256 values against an
old manifest to confirm the PDFs are the same.

## Dev / test split

`splits.json` assigns every downloaded report to one split:

- **dev** (3): 34/10-7, 6407/9-1, 1/9-6 S (the gas-condensate out-of-scope case)
- **test** (8): the other 7 batch 1 reports, plus the 15/9-19 A completion report

**Prompts and rules are tuned on dev only. Test reports must not be
inspected while developing.** That means not opening or reading their
pages, OCR text or rendered images, and not pasting them into a prompt,
until the final evaluation. Running whole-document scripts that don't show
content (triage counts, OCR) is fine.

Exception, already made: to locate the data in the 180-page completion
report, pages 37–39 of 15/9-19 A were read once during data preparation.
`splits.json` records the result (`pvt_pages: [39]`).

## Labeling method

Ground-truth labels (`data/labels/<report_id>.json`) are made by a
**double read with adjudication**, not by one person typing every value.
The two dev oil reports (34/10-7 and 6407/9-1) were labeled during
development. The test reports were labeled the same way after the freeze
(tag `agent-freeze-v2`), with the scripts' `--test` flag; nothing seen on
their pages goes back into the agent (docs/findings.md, "Test-set
labeling").

1. **Reader A: Claude, by eye.** Claude viewed the rendered page PNGs
   (`data/pages/`) and transcribed every target value into
   `<report_id>.reader_a.json`, in the label format of
   `data/labels/README.md`. For the test reports Reader A wrote one line
   per printed table row (`labels/reader_a_src/`), expanded mechanically
   by `scripts/reader_a_build.py`, and flagged each case the conventions
   don't cover with `label_question: <text>` for Itoro:
   - units exactly as printed;
   - DL values per residual oil and separator/flash values per stock-tank
     oil, stated in `basis`;
   - page and table label for each value.
   Illegible values would be `null` with the flag `illegible`; there were none.
2. **Reader B: a second model.** `scripts/label_reader_b.py` sends the same
   pages, one call per page, to `LABEL_CHECK_MODEL` (Gemini 4 Argon) with a
   transcription prompt that states the same rules
   (`pvt_agent.labeling.READER_B_PROMPT`). It saves
   `<report_id>.reader_b.json`. It refuses to run if `LABEL_CHECK_MODEL` is
   the extractor being evaluated (`EXTRACTOR_MODEL` or `DEV_EXTRACTOR_MODEL`),
   so the labels don't favour the system under test. Neither reader sees the
   other's values.
3. **Compare.** `scripts/compare_labels.py` matches values by property, test
   type and pressure (on the same page first, by nearest value; then the
   same number on the same page with other conditions; only then across
   pages). Two readings
   agree if they're equal after rounding to the coarser printed precision and
   their units match apart from case, spaces and dots. Each of these becomes
   one row of `<report_id>.review.xlsx`:
   - value or unit disagreements;
   - values only one reader found;
   - agreed values that fail a validation rule (R1-R10 errors and warnings).
   Each row shows both readings, the page, a link to the PNG and a
   `correct_value` column.
4. **Conventions.** Rows that one of Itoro's labeling conventions settles
   ([labels/CONVENTIONS.md](labels/CONVENTIONS.md)) are pre-filled in green
   and name the convention in `resolved_by`. Most rows are of this kind:
   unit descriptors, conditions attached from elsewhere on the page,
   table-title temperatures.
5. **Adjudicate.** Itoro answers the remaining (yellow) rows and can
   overrule any pre-filled one: the printed value or unit, `a`/`b`, `keep`,
   `drop` or `merge p.N`, optionally followed by field changes such as
   `; temperature=60 °F`. A rule-flag row left blank keeps the agreed
   value.
6. **Finalize.** `scripts/finalize_labels.py` merges the agreed values with
   the answers into `<report_id>.json` and runs `scripts/check_labels.py`.
   Each value's `label_source` records how it was settled:
   - `double_read_agreed`: both readers agreed;
   - `adjudicated_by_itoro`: Itoro decided, in the sheet or through a
     convention.
   Finalize refuses to run if any row still needs an answer, or if either
   reader file changed after the sheet was written.

Itoro's labeling conventions are in [labels/CONVENTIONS.md](labels/CONVENTIONS.md).
Both readers also follow these:
- Narrative text that only repeats a tabulated number is not labeled.
- A "Pb" marker on a row of a viscosity or DL table is not a separate
  bubble-point label.
- Separately measured viscosity tables are `test_type: UNKNOWN`.
- Separator Bofb and stock-tank gravity carry the first-stage pressure.

## Batch 1 selection

`scripts/pick_batch.py` applies the rules: full lab study names first, oil
wellbores only (by `wlbContent`) plus one gas-condensate test case, 0.3–6 MB,
one report per wellbore, at most 3 wellbores per field. Its docstring lists
the tie-breakers.

## Known gap: no recent reports

All PVT-like documents in the FactPages index come from wellbores entered
between 1968 and 1984. For wellbores entered in 2000 or later, the index
has completion reports, completion logs and press releases, but no
standalone PVT or fluid study. Recent PVT reports are distributed through
DISKOS, not FactPages.

## Notes

- `wlbDocumentSize` in the index is in kilobytes (KiB). The candidates CSV
  adds a `size_mb` column.
- Document names are not quite unique in the index, but URLs are, so
  downloaded files are named after the last part of their URL.
