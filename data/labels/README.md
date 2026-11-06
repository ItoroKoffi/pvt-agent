# Hand labels

One file per report: `data/labels/<report_id>.json`, where `report_id` is the
PDF file stem (as in `data/splits.json`). Each file is an `ExtractionRecord`
(`src/pvt_agent/schema.py`), the same format the extractor produces, so
labels and model output can be compared value by value.

- `TEMPLATE.json`: a starting point. Its numbers are made up.
- `extraction_record.schema.json`: JSON Schema of the format, written by
  `scripts/check_labels.py`. In VS Code, map it to `data/labels/*.json`
  (setting `json.schemas`) to get autocomplete and inline errors.

Labels are made by a double read with adjudication: see "Labeling method" in
`data/README.md`. Reader files (`<report_id>.reader_a.json`,
`.reader_b.json`) and review sheets (`.review.xlsx`) sit next to the final
files.

## Workflow

1. Render the report's pages to PNG (200 DPI, `data/pages/<report_id>/`):

   ```bash
   python scripts/render_pages.py data/ocr/<report_id>.pdf
   ```

2. Copy the template and rename it:

   ```bash
   cp data/labels/TEMPLATE.json data/labels/<report_id>.json
   ```

3. Fill it in from the PNGs, not the OCR text. The labels are the ground
   truth for OCR mistakes too.

4. Check it:

   ```bash
   python scripts/check_labels.py
   ```

## What to label

Label **every printed value** of these properties, wherever it appears:

| property | notes |
|---|---|
| `reservoir_temperature`, `reservoir_pressure` | from the summary or sampling pages |
| `bubble_point_pressure` | every determination: CCE, DL, ambient checks, field (DST) |
| `solution_gor` (Rs), `oil_fvf` (Bo) | summary values and **every DL table row** |
| `oil_density`, `oil_viscosity` | summary values and every DL / viscosity table row |
| `stock_tank_api_or_density` | °API or stock-tank density; the unit says which |
| `gas_gravity` | flash, separator and DL gas gravities |
| `gas_fvf` (Bg), `gas_z_factor` (Z) | only if the DL table has those columns |
| `relative_volume` | every CCE ("pressure-volume relations") row: V/Vsat, 1.0 at Pb |
| `oil_compressibility` | if reported (usually CCE above Pb); for an interval, put the interval in `basis` and its upper pressure in `pressure` |

**Separator tests.** Bofb and Rsfb are `oil_fvf` and `solution_gor` with
`test_type: "SEPARATOR"`. The separator stage's pressure and temperature go
in `pressure` and `temperature`. For a multi-stage test, label each stage's
GOR, and the total, with the stage conditions; say which is the total in
`basis`.

**Table rows.** One table row gives one value per property column, and they
all share the same `pressure`, `temperature`, `sample_id` and `table_label`.
The DL pressure column is the `pressure` field, not a property of its own.

**The same property appears more than once.** That's expected: raw DL
values vs. values corrected to separator conditions, several samples,
several separator stages. Label them all, and use `test_type`, `basis` and
`sample_id` to tell them apart.

## Field rules

- `value`: the number **as printed**. Don't convert units or round. If the
  scan is wrong but you can read what was meant, use the printed value and
  explain in `basis` or `flags`.
- `unit_as_printed`: the unit text as printed (`psig`, `SCF/STB`, `gm/cc`,
  `cp`, `°API`). Use `null` if no unit is printed, e.g. for a gas gravity
  or a relative volume.
- `test_type`: `CCE`, `DL`, `SEPARATOR`, `FLASH`, `DST`,
  `CORRECTED_TO_SEPARATOR` or `UNKNOWN`. Older names: "pressure-volume
  relations" is CCE; "differential vaporisation/depletion" is DL; "flash
  separation" is FLASH (one stage) or SEPARATOR (multi-stage).
- `pressure`: required for CCE and DL values (the pressure step), except
  for the bubble point, reservoir pressure and reservoir temperature, which
  are conditions themselves.
- `basis`: free text for whatever is needed to interpret the number, e.g.
  "per barrel of residual oil at 60°F" or "relative to stock-tank oil".
- `provenance.page`: the **1-based PDF page** (as in the PNG file name
  `page_<n>.png`), not the page number printed on the paper.
- `provenance.raw_snippet`: the printed text the value came from (a table
  row or line), copied by eye.
- `provenance.also_on_pages`: other pages that print the same value, e.g.
  a footnote restating the bubble point (optional, 1-based).
- `provenance.extraction_method`: `"manual"` when a person types the value,
  `"vision"` when a reader reads it from the page image (both double-read
  readers).
- `label_source`: final label files only, set by `scripts/finalize_labels.py`
  (`double_read_agreed` or `adjudicated_by_itoro`). Conventions for how to
  record units and conditions: [CONVENTIONS.md](CONVENTIONS.md).
- `created_by`: `"human:<your initials>"` or the reader model id.

### Flags

Use these as needed (the list may grow during validation work):

| flag | when |
|---|---|
| `inequality_lt` / `inequality_gt` | printed as "less than" / "greater than" |
| `illegible` | partly unreadable: record your best reading, or `value: null` if you can't read it at all (null needs this flag) |
| `handwritten` | handwritten value or correction |
| `calculated` | the report says the value is calculated or extrapolated |

## The split rule and labels

Test reports have to be labeled; they are the ground truth. But the
labeling is kept apart from development: label test reports by eye from the
PNGs, and never use their labels or pages to tune prompts, rules or
retrieval. See CLAUDE.md.
