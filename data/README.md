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
