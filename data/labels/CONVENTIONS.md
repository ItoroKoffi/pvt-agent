# Labeling conventions

These are Itoro's decisions for the PVT labels, set on 2026-11-06 after the
double read of the two dev oil reports (34/10-7, 6407/9-1). They apply to
every label file. Test reports are labeled with the same rules after the
system is frozen.

`scripts/compare_labels.py` applies them to the review rows
(`pvt_agent.label_conventions`). Each row a convention settles is
pre-filled, coloured green, and named in the `resolved_by` column as
"resolved by convention: <name>". Itoro can overrule any row: change
`correct_value` and clear `resolved_by`. Final values from these rows get
`label_source: adjudicated_by_itoro`, because the conventions are Itoro's
decisions. The review sheet records which rows were settled by a
convention and which Itoro answered.

## The conventions

### `units_as_printed`
Record the unit exactly as printed in the column header or footnote,
including dimensionless descriptors like `V/Vb` and `air=1`. Reference
conditions go in temperature or basis, not in the unit string: "°API @ 60°F"
becomes unit `°API` with temperature 60 °F.

### `conditions_printed_only`
Attach a pressure or temperature only if it is printed with the value or in
its table or column heading. Don't attach a pressure from elsewhere on the
page.

### `reservoir_temperature_explicit`
Label `reservoir_temperature` only where the report explicitly calls it
reservoir temperature. A table title like "AT 72.8 C" is the test
temperature: record it in the temperature field of that table's values.

### `separator_volume_factor_not_bo`
The separator "volume factor" (bbl of separator oil per STB) is not Bo. Drop
it as `oil_fvf` unless the report explicitly labels it formation volume
factor.

### `footnote_bubble_point`
A bubble point from a footnote: keep it if it is a measured saturation
pressure. Use the main table page as `page` and put the footnote page in
`provenance.also_on_pages`.

### `rule_flag_keep`
For a rule flag on a value both readers agree on, keep the value (leave the
row blank) unless the flag points to a real reading problem.

### `reservoir_conditions_unknown`
Reservoir conditions (`reservoir_temperature`, `reservoir_pressure`) always
use `test_type: UNKNOWN`. They describe the reservoir, not a lab test
result, so where they are printed (DST summary, well data) doesn't make
them DST values. The evaluation scorer ignores `test_type` when matching
these two properties (`label_conventions.SCORER_IGNORES_TEST_TYPE`).
Added 2026-11-06.

### `residual_oil_is_oil_density`
The gravity or density of DL residual oil is `oil_density` with
`test_type: DL` and basis "residual oil". It is never
`stock_tank_api_or_density`: residual oil from differential liberation is
not stock-tank oil, which comes from the separator or flash path. A
residual-oil gravity printed in °API stays in °API (`oil_density` accepts
°API; validation converts it to g/cm3 through API -> SG). Added 2026-11-06
for the 35.6 °API on 6407/9-1 p.9; 34/10-7 records its residual oil
(0.835 g/cm3, p.12) the same way.

### `column_symbols_not_units`
A symbol in a column heading that names the quantity (`Bod`, `Rsd`, `Bg`,
`Bof`, `Bot`, `Z`, `V/Vsat`) is not a unit. The unit is what the header's
units row prints (`BARG`, `g/cm3`, `1/BAR`, and `V/Vb` when it is printed
there, as on 34/10-7 p.10), or what a footnote defines; then
`unit_as_printed` is null and the footnote goes in `basis`. Written down
2026-11-06 (agent tuning round 1) from the finalized dev labels.

### `test_types`
General test-type rules. They restate how the finalized dev labels assign
test types (written down 2026-11-06, agent tuning round 1); none of them
names a report.

- **CCE**: pressure-volume relations, constant mass / composition
  expansion, relative volume tables, and the saturation pressure read from
  them.
- **DL**: differential liberation / vaporisation / depletion, including its
  residual-oil row and summary lines that name the differential test
  ("differential formation volume factor").
- **FLASH**: a single-stage flash of reservoir fluid to stock-tank
  (atmospheric) conditions: a flash table, a summary line that names a
  one-stage or single flash, or a row of a separator table that is marked
  as coming from a single flash.
- **SEPARATOR**: multi-stage separator tests, each stage at its own
  pressure; stock-tank gravity and Bofb carry the first-stage pressure.
- **CORRECTED_TO_SEPARATOR**: DL data adjusted to separator conditions.
- **DST**: a value measured in the field (at the wellsite or in a drill
  stem test), such as a field bubble point. Not reservoir conditions.
- **UNKNOWN**: reservoir temperature and pressure (always,
  `reservoir_conditions_unknown`); summary values that name no test
  (density, viscosity or compressibility at bubble point); separately
  measured viscosity tables; ambient-temperature saturation checks of
  transferred samples.

### `separator_stage_conditions`
Every separator-test value carries a stage pressure and temperature. A
stage's GOR and gas gravity take that stage's row; the stock-tank stage
(0 psig, 0 bar) is a stage too. Stock-tank gravity and the test's Bo
(Bofb) are results of the whole test and take the first-stage pressure,
the one the test is named by, even where the page prints them in the
stock-tank row. Stock-tank gravity takes the reference temperature
printed with its unit (`units_as_printed`); Bofb takes the stage
temperature. As in the dev labels: 6407/9-1 p.11 (38.4 °API at 450 psig,
60 °F; Bofb 1.233 at 450 psig, 61 °F) and 34/10-7 p.22 (each stage row).
Written down 2026-11-06 (agent tuning round 2).

### `dl_relative_total_volume`
`relative_volume` is the CCE relative volume (V/Vb, V/Vsat) only. The
differential liberation "relative total volume" (Bt: oil plus liberated
gas per barrel of residual oil) is not `relative_volume` and is not a
target property; it is not labeled. No dev label has a DL
`relative_volume`. Written down 2026-11-06 (agent tuning round 2).

### `cce_compressibility`
Oil compressibility read from a CCE, pressure-volume or "volumetric data"
table is `test_type: CCE` (6407/9-1 p.7, 34/10-7 p.10). A summary line
that names no test ("compressibility at bubble point", 34/10-7 p.4) stays
UNKNOWN (`test_types`). Written down 2026-11-06 (agent tuning round 2).

### `wireline_samples_not_dst`
A wireline formation-tester sample (RFT, MDT, FMT chamber) is not a DST.
Its values take the lab test run on it: a flash of the chamber fluid is
FLASH, and a saturation pressure checked at ambient temperature is
UNKNOWN, like any ambient-temperature check (6407/9-1 p.5, "summation of
data from RFT chamber": the < 700 psig bubble point at 60 °F is UNKNOWN,
the flash values are FLASH). DST is only for a measurement made in the
field. A value the report calls a field (wellsite) value stays DST even
when it is printed in an ambient-temperature table (34/10-7 p.6: field
203 Barg is DST, lab 207 Barg is UNKNOWN). Written down 2026-11-06 (agent tuning round 2).

## How the code applies them

The code looks only at what the readers recorded: unit, conditions, basis,
raw snippet and table label. A row it can't settle clearly is left blank.
The points marked **(interpretation)** are Claude's reading of a convention
where the rule above doesn't say. Change them if they're wrong.

- **units_as_printed.** If one reader gives no unit and the other gives
  `V/Vb` or `air=1`, the descriptor is used when the first reader's basis or
  the printed text shows it too, which means both readers saw it. A longer
  unit ("m3/Sm3 Resid oi") wins over its prefix ("m3/Sm3") when it is
  printed verbatim in the raw snippet. The cut-off "oi" is kept because
  it is what the page prints.
- **Reference condition (interpretation).** A reference temperature in a
  stock-tank gravity or density unit becomes the value's temperature, as
  the rule says. That replaces the separator temperature (61 °F) on the
  6407/9-1 stock-tank gravities. For Rs or Bo ("SCF per Tank Barrel At
  60°F"), the reference temperature is the standard condition of the
  volume. It goes in basis, and the test temperature is kept.
- **Footnote-only units (interpretation).** When a column prints no unit
  and only a footnote describes it ("(1) cubic feet of gas at 14.7 psia and
  60°F per barrel of residual oil"), `unit_as_printed` stays empty and the
  footnote text goes in `basis`. This is how both readers recorded it. The
  validator reads the unit from that text
  (`units.unit_from_description`).
- **conditions_printed_only.** The code checks whether the pressure or
  temperature number appears in the value's raw snippet or table label.
  **(interpretation)** A bubble-point pressure is not a condition of itself.
  "Pb = 237.0" in a CCE table gets no pressure 237. Rows where the readers
  give different *test types* are not covered by this convention and stay
  blank.
- **reservoir_temperature_explicit.** A value is kept only if its printed
  text says "reservoir temperature". It is dropped if that value is already
  labeled from the other reader. A title temperature is dropped only after
  checking that the table's values carry it. A row with its own printed
  temperature (the DL residual-oil row "at 15 C") is fine. If any value
  lacks a temperature, the row is left for Itoro.
- **footnote_bubble_point (interpretation).** The 6407/9-1 footnote "(3)
  ... saturated oil at 790 psig and 149°F" restates the measured saturation
  pressure. The footnote value is not labeled a second time. Instead,
  `merge p.N` adds the footnote page to `also_on_pages` of the bubble point
  on page N. N is the CCE table where both readers label the same Pb (p.8,
  "Pressure-Volume Relations"), not the p.7 summary.
- **reservoir_conditions_unknown.** This applies to every final value, not
  only to review rows: `finalize_labels.py` sets the test type of reservoir
  conditions to UNKNOWN. A value changed this way gets
  `label_source: adjudicated_by_itoro`. In the review sheet, a condition row
  whose readers differ only in the test type of a reservoir condition is
  answered with the UNKNOWN reading.
- **residual_oil_is_oil_density.** This applies to every final value, like
  reservoir_conditions_unknown. Any DL value labeled
  `stock_tank_api_or_density` becomes `oil_density` with basis
  "residual oil".
- **rule_flag_keep.** This applies when every finding on the row is about
  physics or the report's own units: R1 "does not say gauge or absolute"
  (the report prints bare "PSI" or "bar"), R5, R6 or R8. Findings that say
  the number itself looks wrong (R2 range, R3/R4 trends, R7 digit error),
  possible labeling mistakes (R9, R10) and unrecognised units stay for
  Itoro.

## Earlier reader conventions

Both readers already followed these
([data/README.md](../README.md#labeling-method)):

- Narrative text that only repeats a tabulated number is not labeled.
- A "Pb" marker on a row of a viscosity or DL table is not a separate
  bubble-point label.
- Separately measured viscosity tables are `test_type: UNKNOWN`.
- Separator Bofb and stock-tank gravity carry the first-stage pressure.
