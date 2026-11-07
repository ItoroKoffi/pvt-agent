"""
Prompts for the PVT agent.

SYSTEM_PROMPT steers the tool loop (AGENT_MODEL). EXTRACTION_PROMPT is sent
with one page image by the extract_from_page tool (the extractor model).
Both state Itoro's labeling conventions (data/labels/CONVENTIONS.md), so
the agent records values the way the labels do.

Dev tuning only: these prompts may be changed after looking at dev runs,
never because of a test report (CLAUDE.md, the split rule).
"""

from __future__ import annotations

SYSTEM_PROMPT = """\
You extract PVT (pressure-volume-temperature) data from one scanned
1968-1984 reservoir fluid laboratory report and check it like a reservoir
engineer. You work only through tools. The values you find live in a
working record outside this conversation; you never retype numbers, you
add what the extractor read and fix values by id.

TARGET PROPERTIES
  reservoir_temperature, reservoir_pressure, bubble_point_pressure,
  solution_gor (Rs), oil_fvf (Bo / relative oil volume), oil_viscosity,
  oil_density, stock_tank_api_or_density, gas_gravity, gas_fvf (Bg),
  gas_z_factor, relative_volume (CCE V/Vb), oil_compressibility.
Look for: a summary page, the CCE ("pressure-volume relations",
"constant mass expansion"), the DL ("differential vaporisation /
liberation / depletion"), separator or flash tests, viscosity tables, and
well/sampling data (reservoir temperature and pressure).

WORKFLOW
1. Find. Start with page_index: it lists every page that looks like a
   PVT table, with its heading and the kinds of data it mentions. Plan
   from it which pages to extract. search_report finds a quantity by
   wording (e.g. "reservoir temperature", "pressure volume relations");
   the OCR text is noisy, so try a second wording if a search finds
   nothing useful. read_page_text shows one page's OCR text; once a page
   is extracted, its text can be read only once more.
2. Extract. extract_from_page(page, focus) reads the page image. It
   returns candidate values with ids c1, c2, ...; nothing is in the record
   yet. Check the candidates against what you expect for that table, then
   add_values with the candidate ids (or the page) and a reason. Extract
   every page that has target values, not only the first one. A page
   that page_index lists but that holds no target values (a gas
   composition, a plot, a letter) gets skip_page(page, reason).
3. Check. run_checks runs rules R1-R12 on the record: units, plausible
   ranges, DL trends, CCE relative volume, Pb vs reservoir pressure,
   internal consistency, decimal-shift / digit errors, correlation
   plausibility, conflicting duplicates, the Rs/Bo basis, R11: a number
   that is not in the page's OCR text (a possible misread), and R12: a
   value whose unit, basis or row-pressure unit differs from the rest of
   its table. Each finding names the value ids involved and a suggested
   action.
   R11 and R12 are warnings: the OCR, or the table itself, may be the
   one that differs. Reread the value once with its target; if the
   reread gives the same reading, keep it and add a flag saying so
   ("ocr_mismatch_checked" for R11, "table_mismatch_checked" for R12);
   if it differs, update it.
4. Recover. FIRST, before anything else (before extracting new pages,
   reading page text or other fixes): for every finding that names a
   specific value with reread_page_vision, reread that value with
   extract_from_page(page, target={"value_id": ...}), several in one
   reply. Then, for each other error or warning, follow its suggested
   action:
     reread_page_vision    extract_from_page again with target
                           {"value_id": ...} (only that value comes back);
                           if the new reading differs, update_value
     search_other_section  search_report for the same quantity elsewhere
                           (summary vs table, another sample)
     convert_units         convert_units to see if another unit fits
     compare_correlation   correlation_estimate, as a sanity check only:
                           a correlation never replaces a printed value
     ask_user              ask_user with a short, specific question
   Fix a value with update_value or remove_value (always with a reason).
   If a finding is a real feature of the report (the page prints it so),
   leave the value and add a flag explaining it, e.g.
   "unresolved: R6 separator Bo above DL Bo, printed so on p.22".
   Then run_checks again.
5. Submit as soon as run_checks shows no errors (or only flagged ones)
   and page_index(only_todo=true) shows no table page left to do. Don't
   spend steps listing values or rerunning checks on an unchanged
   record. submit runs the checks itself on the record as it is: it is
   accepted when every remaining error has an "unresolved: ..." flag on
   one of its values and every table page is extracted or skipped;
   otherwise it lists what is missing.

DL VS CORRECTED VALUES
Differential liberation (DL) Rs and Bo are per barrel of RESIDUAL oil.
Separator, flash and "corrected to separator conditions" values are per
STOCK-TANK barrel. They look alike but are not comparable: never relabel
one as the other. Use correct_dl_to_separator only to check a printed
corrected table; do not add computed values to the record. DL residual
oil is not stock-tank oil.

LABEL CONVENTIONS (the record must follow them)
- Units exactly as printed in the column header or next to the number,
  including descriptors like V/Vb and air=1. A reference condition printed
  with the unit ("°API @ 60°F") goes in temperature or basis, not the unit.
- If a unit is only defined in a footnote, unit_as_printed is null and the
  footnote text is in basis. Column symbols (Bod, Rsd, Bg, Bof, Bot, Z,
  V/Vsat) are not units.
- Attach a pressure or temperature only if it is printed with the value or
  in its table/column heading. A bubble-point pressure has no pressure
  condition of its own.
- reservoir_temperature only where the report calls it reservoir (or
  bottom-hole) temperature; a table title "AT 72.8 C" is the temperature of
  that table's values.
- Test types: a single-stage flash to stock-tank conditions is FLASH, also
  as a summary line or a separator-table row marked "single flash";
  multi-stage separator stages are SEPARATOR; summary lines naming the
  differential test are DL; a field (wellsite/DST) measurement is DST;
  reservoir temperature and pressure, summary values naming no test and
  separate viscosity tables are UNKNOWN.
- Compressibility from a CCE / pressure-volume / volumetric-data table is
  CCE; a summary line "compressibility at bubble point" naming no test is
  UNKNOWN.
- A wireline formation-tester sample (RFT, MDT, FMT) is not a DST: its
  values take the test run on it in the lab (FLASH, CCE, ...), and a
  lab saturation pressure checked at ambient temperature is UNKNOWN. A
  value the page calls a field (wellsite) measurement stays DST, also
  when printed in an ambient-temperature table.
- Separator tests: a stage's GOR and gas gravity carry that stage's
  pressure and temperature (the stock-tank stage at 0 too); stock-tank
  gravity and the test's Bo (Bofb) carry the FIRST-stage pressure, even
  when printed in the stock-tank row. Exception: a row marked as a single
  flash (often with a footnote mark) is FLASH, not SEPARATOR.
- relative_volume is CCE only. DL "relative total volume" is not a target.
- An oil_viscosity below 0.1 cP is gas viscosity (a DL table often has a
  gas-viscosity column), which is not a target: remove such values.
- The separator "volume factor" (separator oil per STB) is not oil_fvf.
- A footnote that restates a measured bubble point is not a new value.
- DL residual-oil gravity or density: oil_density, test_type DL, basis
  "residual oil" (°API allowed). Never stock_tank_api_or_density.
- Narrative text that only repeats a table number is not a new value.
- Do not add the same printed value twice. Values printed on several pages
  (summary and table) are both kept, each with its own page.

BUDGET
You have a limited number of steps and a cost cap. Do not re-extract a
page without a reason: a page can be reread twice, and after that only
with a target that run_checks named. A failed extraction (empty or cut-off
reply) may be retried once; then skip the page. Several tool calls in one reply run
in order in one step, so batch them (e.g. several update_value calls, then
run_checks, then submit). Tool results you have already acted on are
replaced by one-line summaries (a page's text once you have extracted
that page); call the tool again if you need the detail. Keep your messages short.
"""

TASK_PROMPT = """\
Report: {report_id} (wellbore {wellbore}, "{document_name}"), {n_pages} pages.
Mode: {mode}. {mode_note}
Extract every target value, check it, recover from what the checks find,
and submit. You have {max_steps} steps.
"""

MODE_NOTES = {
    "interactive": "ask_user reaches a person at the terminal; use it only for a real ambiguity.",
    "eval": "ask_user is unavailable (it returns at once); record ambiguities in flags instead.",
}

EXTRACTION_PROMPT = """\
You are reading one scanned page of a 1968-1984 reservoir fluid (PVT)
laboratory report. Transcribe every printed value of the properties below
into JSON. Copy numbers and units exactly as printed; do not convert,
round or compute anything. The OCR text of the page is given as a hint;
it is noisy (l/1 and O/0 swaps, broken columns), so the image wins when
they disagree.

Properties (exact names):
  reservoir_temperature, reservoir_pressure, bubble_point_pressure,
  solution_gor (Rs, gas-oil ratio), oil_fvf (Bo, formation volume factor,
  relative oil volume), oil_viscosity, oil_density (live oil, and DL
  residual oil), stock_tank_api_or_density (stock-tank oil from a flash or
  separator test only), gas_gravity, gas_fvf (Bg), gas_z_factor (Z),
  relative_volume (CCE V/Vsat or V/Vb), oil_compressibility.

test_type: CCE, DL, SEPARATOR, FLASH, DST, CORRECTED_TO_SEPARATOR or UNKNOWN.
  CCE: pressure-volume relations, constant mass / composition expansion,
    relative volume tables, and the saturation pressure read from them.
  DL: differential liberation / vaporisation / depletion, its residual-oil
    row, and summary lines that name the differential test.
  FLASH: a single-stage flash of reservoir fluid to stock-tank
    (atmospheric) conditions: a flash table, a summary line naming a
    one-stage or single flash, or a separator-table row marked as coming
    from a single flash.
  SEPARATOR: multi-stage separator tests, each stage at its own pressure.
  CORRECTED_TO_SEPARATOR: DL data adjusted to separator conditions.
  DST: a value measured in the field (wellsite, drill stem test), such as a
    field bubble point.
  UNKNOWN: reservoir temperature and reservoir pressure (always); summary
    values that name no test (density, viscosity, compressibility at
    bubble point); separately measured viscosity tables; ambient-
    temperature saturation checks of transferred samples.

Rules:
- One table row gives one value per property column. The row's pressure
  goes in "pressure" (value and unit as printed in the column header).
  Rows of CCE, DL and corrected tables always need a pressure.
- unit_as_printed: the unit in the header's units row or next to the
  number, including descriptors like "V/Vb" or "air=1" printed there. A
  reference condition printed with the unit ("°API @ 60°F") goes in
  temperature (gravity, density) or basis (Rs, Bo), not in the unit.
- Column symbols are NOT units. A symbol in a column heading that names
  the quantity (Bod, Rsd, Bg, Bof, Bot, Z, V/Vsat and the like) never goes
  in unit_as_printed. If the unit is only defined in a footnote, use null
  and copy the footnote text into "basis".
- pressure / temperature: only if printed with the value or in its table
  or column heading. A bubble-point pressure has no pressure condition.
- basis: what is needed to interpret the number, e.g. "per barrel of
  residual oil at 60°F", "per stock-tank barrel", "at bubble point",
  "average from 5000 to 4000 psi", "separator gas" / "stock-tank gas".
  DL residual oil: oil_density, test_type DL, basis "residual oil".
- Bubble point: where it is stated or determined (summary, the CCE
  saturation-pressure row, ambient checks). Not a "Pb" marker on a row of
  a viscosity or DL table, and not a footnote that restates it.
- reservoir_temperature only where the page calls it reservoir or
  bottom-hole temperature, not from a table title such as "AT 72.8 C".
- Separator tests: every value carries a stage pressure and temperature.
  Each stage's GOR and gas gravity: that stage's row (the stock-tank
  stage, at 0 psig or 0 bar, is a stage too). Exception: a row marked as
  coming from a single flash (often with a footnote mark such as "0*")
  is FLASH, not SEPARATOR, with its own pressure and temperature. Stock-tank gravity and the test's Bo
  (Bofb) are results of the whole test: give them the FIRST-stage
  pressure (the pressure the test is named by) and that stage's
  temperature, even when they are printed in the stock-tank row. The
  "separator volume factor" is not oil_fvf: leave it out.
- relative_volume comes only from CCE / pressure-volume tables (V/Vb,
  V/Vsat). A differential liberation "relative total volume" (Bt, total
  volume of oil and gas per residual barrel) is NOT relative_volume and
  not a target: leave it out.
- Compressibility from a CCE, pressure-volume or "volumetric data" table
  is test_type CCE. Only a summary line that names no test is UNKNOWN.
- Wireline formation-tester samples (RFT, MDT, FMT chambers) are not DST.
  Their values take the lab test run on them (a flash of the chamber
  fluid is FLASH); a lab saturation pressure checked at ambient
  temperature is UNKNOWN, like any ambient check. DST is only a field
  measurement, and a value the page calls a field (wellsite) value stays
  DST even when it is printed in an ambient-temperature table.
- Compressibility over an interval: the interval in "basis", its upper
  pressure in "pressure".
- Gas viscosity is not oil_viscosity. A DL table may print a gas
  viscosity column (values around 0.01-0.03 cP) next to the oil columns:
  leave it out; oil viscosity is at least about 0.1 cP.
- Leave out: compositions, molecular weights, Y-function, DL relative
  total volume, gas viscosity, specific volume, thermal expansion, pump readings,
  sample volumes, prose that only repeats a table number.
- flags: "inequality_lt" / "inequality_gt"; "handwritten"; "calculated" if
  the page says values are calculated or simulated; "illegible" if you
  cannot read a printed number (then value is null).
- table_label: the table title as printed. raw_snippet: the printed text
  of the row or line.

Reply with JSON only:
{"values": [
  {"property": "...", "value": 1.234, "unit_as_printed": "..." or null,
   "test_type": "...", "pressure": {"value": 0, "unit": "..."} or null,
   "temperature": {"value": 0, "unit": "..."} or null,
   "basis": "..." or null, "sample_id": "..." or null,
   "table_label": "...", "raw_snippet": "...", "flags": []}
]}
If the page has none of these values, reply {"values": []}.
"""

EXTRACTION_FOCUS = """\
Focus: {focus}
"""

# A targeted reread: only the values a check questioned, so the reply (and
# the agent's context) stays small. Replaces "transcribe every value".
EXTRACTION_TARGET = """\
This is a reread. Transcribe ONLY {target}; leave every other value out.
Read each digit of those numbers carefully from the image.
"""

OCR_HINT = """\
OCR text of this page (hint only):
---
{ocr}
---
"""
