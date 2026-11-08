# Label decisions for the test reports

Itoro's decisions of 2026-11-07 on the test-set review sheets
(`data/labels/<report_id>.review.xlsx`), made after the double read and
before any system has run on a test report.

**Labels only.** Nothing here is read by the agent, the validation rules,
the prompts or `pvt_agent.label_conventions`. `CONVENTIONS.md` is
unchanged, and these decisions are not conventions: they settle rows of
these eight reports.

`scripts/apply_label_decisions.py` writes the answers into the sheets'
`review` tab. Each row gets its answer, `resolved_by` = "decision <tag>
(LABEL_DECISIONS_TEST.md)" and the reason in `note`, with the answer cell in
light blue. Item ids and answers are listed in that script, by report.
`finalize_labels.py --test` counts these rows as Itoro's.

## Itoro's decisions

| Tag | Decision |
|---|---|
| D1 | Unrecognised-unit flags (R1 on a unit the validator doesn't know): keep the agreed value (blank answer). |
| D2 | Field values from well-data / well-test sheets (producing GOR, field oil gravity, field separator gas gravity, flowing bottom-hole pressure): keep. Test type DST if from a well test, otherwise UNKNOWN. Reservoir conditions stay UNKNOWN (`reservoir_conditions_unknown`). |
| D3 | Metric + field duplicates (34/10-1): label once, in the units printed first; drop the other. On 34/10-1 the metric value is always printed first and the field value follows in parentheses ("260.2 (3774)", "atm (0)", "228 BAR (3307 psig)"). |
| D4 | Separator-liquid values (2/11-6 S): drop if they describe the recombination sample (sampling data); keep under the existing conventions if they are separator-test results. |
| D5 | Total liberated-gas gravity (34/10-3): keep as gas_gravity, DL, basis "total liberated gas", pressure 0. |
| D6 | Superscript-only unit differences (`Sm³` vs `Sm3`): moot since the scorer fix (`docs/findings.md`, "Scorer fix before the test run"); keep Reader A's spelling. |
| D7 | 7/12-6 p.7 CCE 2.0664 at 202 psig: keep the printed value, with the note in basis. It is an agreed value and already carries Reader A's note ("printed 2.0664, out of trend ...; probably a typing error for 3.0664"), so no row changes. |

**D4, which case each is.** 2/11-6 S has two separator-liquid values, items
15 and 16: the liquid density 0.787 g/cm3 (100 psig, 142 °F) and 0.798
g/cm3 (10 psig, 160 °F). Both are results of the p.25 separator test (100
→ 10 → 0 psig), printed in its stage rows. Neither describes the
recombination sample, so both are kept as `oil_density`, SEPARATOR, at
their stage conditions (`separator_stage_conditions`).

## Existing conventions applied to rows the code leaves blank

`label_conventions.prefill` doesn't settle a row where the readers give
different test types, or an only-one-reader row. Where a convention in
`CONVENTIONS.md` decides such a row, the script applies it by hand, tagged
`C:<convention>`. Itoro can overrule any of them in the sheet.

| Tag | Rows | What it decides |
|---|---|---|
| C:column_symbols_not_units | 46 (2/4-3 p.7–8, 2/4-5 p.5–6) | `V/Vsat` in the relative-volume heading is the column symbol, not a unit: unit null (Reader A). |
| C:test_types | 15 | Saturation pressure from a CCE / volumetric-data page is CCE; a one-stage separator test or single-stage flash table is FLASH; summary viscosity at Pi / Pb names no test (UNKNOWN). |
| C:cce_compressibility | 6 | Compressibility from a CCE / volumetric-data table is CCE. |
| C:residual_oil_is_oil_density | 12 | DL residual-oil gravity that Reader B missed: kept as oil_density DL; Reader B's residual oil labeled as stock-tank density (34/10-1 item 58) dropped. |
| C:separator_volume_factor_not_bo | 2 | 34/10-1 p.8 footnote (4) separator volume factor (Reader B only): dropped. |
| C:restatement | 16 | A value printed again elsewhere (the cover letter on p.2, a sampling sheet repeating the well data): not labeled twice (earlier reader convention, "narrative text that only repeats a tabulated number is not labeled"). `merge p.N` adds the page to `also_on_pages` of the labeled value; "drop" where it is the same page or the target is not unique. |
| C:rule_flag_keep | 25 | Rule flags that are rule limits, kept (blank): R1 on bare BAR and R12 on 34/10-1's mixed BAR/atm tables; R4 on 7/12-6 compares with the Pb of another temperature (every flagged pressure is above the Pb of its own table: 978 psig at 60 °F, 1316 psig at 180 °F); R9 on 7/12-6 p.19 vs p.21 (two separator tests, 520-140-30-0 and 520-125-0 psig); R9 on 2/11-6 S Pi 6950 vs flowing BHP 6587 (explained by the basis); R1 "no unit printed" where the cell prints none. |
| D3+C:conditions_printed_only | 8 | 34/10-1 p.7 last DL row and p.9 viscosity: the row prints "atm (0)", so the pressure is 1 atm (Reader A), not 0 psig. The scorer treats the two as the same pressure. |

## Counts

| Report | Open rows before | Decided | Still open |
|---|---|---|---|
| 15/9-19 A | 9 | 7 | 2 |
| 2/11-6 S | 86 | 86 | 0 |
| 2/4-3 | 83 | 69 | 14 |
| 2/4-5 | 73 | 59 | 14 |
| 34/10-1 | 60 | 52 | 8 |
| 34/10-3 | 13 | 12 | 1 |
| 7/12-6 | 39 | 33 | 6 |
| 7/8-3 | 11 | 9 | 2 |
| total | 374 | 327 | 47 |

By tag: D1 142, D2 20 (2 of them with D6), D3 33 (8 of them with
conditions_printed_only), D4 2, D5 1, D6 7, C:* 122.

## Questions left after D1-D7, with Itoro's answers (2026-11-07)

| Q | Report, items | Question | Answer |
|---|---|---|---|
| Q1 | 15/9-19 A 3, 6; 34/10-1 1 | Gas gravity units printed with parentheses: `air = 1` (A) vs `(air = 1)` (B). On 15/9-19 A also: keep 0.724, and as which test type? | No parentheses (Reader A's `air = 1` / `AIR=1`); keep 0.724 as DST (`a; test_type=DST`). |
| Q2 | 2/4-3 77–90; 2/4-5 66–74, 76–80 | Reader B labeled the DL "gas/oil ratio liberated" column as solution_gor; Reader A labeled the "in solution" column only. | Drop. |
| Q3 | 34/10-1 2, 40, 46 | p.8 gas gravities 0.6147, 0.6995, 0.8134: no unit (A) vs `air=1` (B); for 40 and 46 also 1 atm (A) vs no pressure (B). | `air=1` and 1 atm: item 2 takes Reader B's unit with its 42.4 BAR stage pressure; 40 and 46 keep 1 atm and get unit `air=1`. |
| Q4 | 34/10-1 77 | p.2 DL Bo 1.275 "saturated liquid/stock tank liquid": R10 says a DL Bo per stock-tank barrel. | Keep as printed; basis note "per stock-tank barrel" appended. |
| Q5 | 34/10-1 181, 183, 185 | Table 7 GORs computed by a flash program (72.4, 82.7, 85.9 m3/m3, labeled SEPARATOR). | Keep (SEPARATOR); basis note "computed (flash program)" appended. |
| Q6 | 34/10-3 8 | p.4 FLASH Bo 1.23: no pressure (A) vs 218.3 bar, 346.45 K (B). | Reader A (no pressure). |
| Q7 | 7/12-6 27, 29, 31, 39, 45 | Reader B only: entries at 7160 psig (p.11 RV 0.9238, p.12 density 0.69 g/cc, p.15 viscosity 0.454) and stage-sum total GORs (p.19 463, p.21 437); B calls p.15, p.21 and the p.12 calculation handwritten. | Drop the handwritten / hand-calculated values. Checked on the page images: the p.11 "7160 / 0.9238" and the p.19 "463" are pencil additions beside the typed table, not typed values, so all five are dropped. |
| Q8 | 7/12-6 32 | Reader B only: p.17 shrinkage factor 0.6906 Vr/Vsat as oil_fvf. | Drop. |
| Q9 | 7/8-3 16 | p.7 CCE point 1.7777 at 574 psig, circled by hand as "Spurious Data Point". | Keep; basis note "marked spurious by lab" appended. |
| Q10 | 7/8-3 17 | p.2 room-temperature saturation pressure 31 psig of the separator oil samples (R2: below the range). | Drop. |

The answers to Q1-Q10 are written by `apply_label_decisions.py` with tags
Q1-Q10. Appending a basis note and changing a test type needed two new
answer changes, `basis+=` and `test_type=` (`labeling.apply_changes`; the
labeling scripts only).

After these answers no review row is open (374 of 374 answered:
D1-D7 205, existing conventions 122, Q1-Q10 47).
