#!/usr/bin/env python3
"""
apply_label_decisions.py - write Itoro's bulk labeling decisions for the
test reports into their review sheets (data/labels/<report_id>.review.xlsx).

The decisions are recorded in data/labels/LABEL_DECISIONS_TEST.md. They
apply to labels only: nothing here is read by the agent, the validation
rules or the label conventions, and CONVENTIONS.md is unchanged.

Each answer is listed below by report and review-sheet item_id, with the
decision that gives it:
  D1-D7   Itoro's decisions of 2026-11-07 (LABEL_DECISIONS_TEST.md)
  C:<name> an existing convention (CONVENTIONS.md) that decides the row,
           applied by hand where label_conventions.prefill leaves it blank
           (mostly rows where the readers give different test types)
  Q1-Q10  Itoro's answers to the questions left after D1-D7
          (LABEL_DECISIONS_TEST.md)
  OPEN    a question for Itoro; the answer cell is left blank (none left)

The answer goes in correct_value, "decision <tag> (LABEL_DECISIONS_TEST.md)"
in resolved_by, and the reason in note. A row Itoro has already answered
is never overwritten. The comparison is rebuilt first and must match the
sheet (same reader files, same item ids), as in finalize_labels.py.

Usage:
  python scripts/apply_label_decisions.py            # all test reports
  python scripts/apply_label_decisions.py --dry-run  # show, write nothing
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass

from openpyxl import load_workbook
from openpyxl.styles import PatternFill

from pvt_agent.label_conventions import prefill
from pvt_agent.labeling import (
    ANSWER_COL,
    RESOLVED_COL,
    compare,
    file_sha256,
    read_review,
    reader_path,
    resolve_label_report,
    review_path,
    without_questions,
)
from pvt_agent.schema import ExtractionRecord

DECISIONS_FILE = "LABEL_DECISIONS_TEST.md"
DECIDED_FILL = PatternFill("solid", fgColor="DDEBF7")  # light blue: decided in bulk


@dataclass(frozen=True)
class Decision:
    """One answer for a set of review rows."""

    items: tuple[int, ...]
    answer: str | None  # None: leave blank (a rule flag kept, or OPEN)
    tag: str
    why: str


def d(items: int | range | tuple[int, ...], answer: str | None, tag: str, why: str) -> Decision:
    ids = (items,) if isinstance(items, int) else tuple(items)
    return Decision(ids, answer, tag, why)


UNREC = "D1: unrecognised-unit flag; the agreed value is kept"
FIELD = "D2: field value from the well-data / well-test sheet; kept"
RESID = "C:residual_oil_is_oil_density: DL residual oil is oil_density; Reader B missed it"
RULE_LIMIT = "rule_flag_keep: the flag is a rule limit, not a reading problem"

DECISIONS: dict[str, list[Decision]] = {
    "15/9-19 A": [
        d((1, 4), "a", "D2+D6", "field GOR from the DST table, test_type DST; superscript-only "
                                "unit difference, Reader A's spelling"),
        d((2, 5), "a", "D6", "superscript-only unit difference, Reader A's spelling"),
        d((10, 11), "keep", "D2", "flowing bottom-hole pressure during the test: field value, "
                                  "kept (reservoir conditions are UNKNOWN by convention)"),
        d(15, None, "C:rule_flag_keep", "R1: the cell prints no unit; the agreed value is kept"),
        d((3, 6), "a; test_type=DST", "Q1", "unit without parentheses (Reader A); gas gravity in the "
                                           "DST table kept as DST"),
    ],
    "2/11-6 S": [
        d((2, 3), "a", "C:test_types", "summary viscosity at Pi / Pb names no test: UNKNOWN"),
        d((5, 6, 8, 9), "keep", "C:residual_oil_is_oil_density", RESID),
        d(7, "keep", "D2", "flowing bottom-hole pressure during sampling: field value"),
        d((15, 16), "keep", "D4", "separator-test result (p.25 separator test, stage "
                                  "conditions), not recombination-sample data: kept as "
                                  "oil_density SEPARATOR"),
        d(17, None, "C:rule_flag_keep", "R9: Pi 6950 vs flowing BHP 6587 is explained by the "
                                        "basis; " + RULE_LIMIT),
        d((22, 23), "keep", "D2", "field separator gas gravity / field GLR from the sampling "
                                  "data of DST 1: test_type DST"),
        d(tuple(range(18, 22)) + tuple(range(24, 94)), None, "D1", UNREC),
    ],
    "2/4-3": [
        d(tuple(range(1, 22)) + (50, 51), "a", "C:column_symbols_not_units",
          "V/Vsat is the column symbol, not a unit: unit null"),
        d(62, "a", "D2", "field stock-tank gravity, DST; Reader A's conditions (no pressure "
                         "printed with it)"),
        d(64, "b", "D2", "field primary separator gas gravity of the DST sample: test_type DST"),
        d(65, "a", "C:test_types", "saturation pressure from the volumetric data (CCE) page"),
        d((66, 67, 68), "a", "C:cce_compressibility", "compressibility from the volumetric "
                                                      "data page is CCE"),
        d(70, "keep", "D2", "flowing bottom-hole pressure during sampling: field value"),
        d(71, "keep", "C:residual_oil_is_oil_density", RESID),
        d(72, "drop", "C:restatement", "second printing of 35.3 °API on p.4, labeled once (item 62)"),
        d(73, "merge p.5", "C:restatement", "p.4 restates the p.5 gas gravity 0.661"),
        d(74, "merge p.4", "C:restatement", "p.5 restates the p.4 separator GOR 1165"),
        d(tuple(range(77, 91)), "drop", "Q2", "liberated-gas GOR column is not solution_gor"),
        d((97, 98), "keep", "D2", "field GORs from the well-data sheet, test_type DST "
                                  "(R9: different bases, produced GLR vs per bbl separator liquid)"),
        d(tuple(range(99, 132)), None, "D1", UNREC),
    ],
    "2/4-5": [
        d(tuple(range(1, 21)) + (46, 47, 48), "a", "C:column_symbols_not_units",
          "V/Vsat is the column symbol, not a unit: unit null"),
        d(62, "a", "C:test_types", "saturation pressure from the volumetric data (CCE) page"),
        d(63, "keep", "C:residual_oil_is_oil_density", RESID),
        d(tuple(range(66, 75)) + tuple(range(76, 81)), "drop", "Q2",
          "liberated-gas GOR column is not solution_gor"),
        d((83, 84), "keep", "D2", "field oil gravity / field GOR during sampling, test_type DST"),
        d(range(88, 120), None, "D1", UNREC),
    ],
    "34/10-1": [
        d(1, "a", "Q1", "unit without parentheses (Reader A)"),
        d(2, "b", "Q3", "unit air=1 (Reader B); stage pressure 42.4 BAR kept"),
        d((40, 46), "a; unit=air=1", "Q3", "unit air=1, pressure 1 atm (stage row)"),
        d((4, 9) + tuple(range(13, 22)) + (24, 30, 72, 73, 76, 102), "drop", "D3",
          "field-unit restatement of a metric value printed first on the same page"),
        d((52, 55) + tuple(range(66, 72)), "drop", "D3",
          "field-unit restatement (Reader B only); the metric value is labeled"),
        d((22, 23, 25, 26, 27, 28, 29, 47), "a", "D3+C:conditions_printed_only",
          "the row prints 'atm (0)': atm first, 0 psig is the field restatement"),
        d(48, "keep", "C:residual_oil_is_oil_density", RESID),
        d(51, "merge p.6", "C:restatement", "p.3 restates the measured Pb 260.2 BAR of p.6"),
        d(58, "drop", "C:residual_oil_is_oil_density", "Reader B's residual oil as stock-tank "
                                                       "density; labeled as oil_density (item 48)"),
        d((59, 60), "drop", "C:separator_volume_factor_not_bo",
          "footnote (4) separator volume factor, not Bo"),
        d(77, "keep; basis+=per stock-tank barrel", "Q4", "kept as printed (DL); R10 explained"),
        d((79,) + tuple(range(158, 165)), None, "C:rule_flag_keep",
          "R1 (bare BAR, no unit) and R12 (the table mixes BAR and atm rows): " + RULE_LIMIT),
        d((101, 165, 166), None, "D1", UNREC),
        d((180, 182, 184), "keep", "D2", "Table 7 field-measured first-stage GOR, test_type DST"),
        d((181, 183, 185), "keep; basis+=computed (flash program)", "Q5",
          "Table 7 GOR computed by a flash program, kept as SEPARATOR"),
    ],
    "34/10-3": [
        d(range(1, 6), "a", "D6", "superscript-only unit difference, Reader A's spelling"),
        d(8, "a", "Q6", "Reader A: no pressure"),
        d(range(12, 16), "a", "C:test_types", "one-stage separator test to 1.013 bar and "
                                              "288.15 K is a single flash: FLASH"),
        d((16, 17), "keep", "C:residual_oil_is_oil_density", RESID),
        d(18, "keep; pressure=0 bar; basis=total liberated gas", "D5",
          "total liberated-gas gravity: gas_gravity DL at pressure 0"),
    ],
    "7/12-6": [
        d((5, 7, 9), "a", "C:test_types", "saturation pressure read from the pressure-volume "
                                          "(CCE) table at that temperature"),
        d((10, 11, 12), "a", "C:cce_compressibility", "compressibility from the CCE table"),
        d((13, 14, 15, 16), "a", "C:test_types", "single stage flash table: FLASH; reference "
                                                 "temperature not in the unit; Vsat/Vr is a "
                                                 "column symbol"),
        d(17, "keep", "C:residual_oil_is_oil_density", RESID),
        d(18, "merge p.6", "C:restatement", "the letter (p.2) restates the 60 °F Pb"),
        d(19, "merge p.8", "C:restatement", "the letter restates the 180 °F Pb"),
        d(20, "merge p.10", "C:restatement", "the letter restates the 300 °F Pb"),
        d(22, "drop", "C:restatement", "the letter restates the minimum viscosity (p.15)"),
        d(23, "merge p.15", "C:restatement", "the letter restates the atmospheric viscosity"),
        d(24, "drop", "C:restatement", "second printing of the field GOR 189 on p.4 (item 48)"),
        d((27, 29, 31, 39, 45), "drop", "Q7", "handwritten or hand-calculated, not the typed "
                                              "tables (p.11 7160/0.9238 and p.19 463 checked "
                                              "on the page images: pencil)"),
        d(32, "drop", "Q8", "shrinkage factor is not Bo"),
        d(48, "keep", "D2", "field GOR during sampling, test_type DST"),
        d(range(52, 57), None, "C:rule_flag_keep",
          "R4 compares with the Pb of another temperature; each pressure is above the Pb of "
          "its own table (978 psig at 60 °F, 1316 psig at 180 °F): " + RULE_LIMIT),
        d(range(57, 67), None, "C:rule_flag_keep",
          "R9: p.19 and p.21 are two separator tests (520-140-30-0 and 520-125-0 psig); "
          + RULE_LIMIT),
    ],
    "7/8-3": [
        d(3, "b", "D2", "field primary separator gas gravity of the DST sample: test_type DST"),
        d(4, "keep", "C:residual_oil_is_oil_density", RESID),
        d(5, "merge p.4", "C:restatement", "the letter (p.2) restates the field GOR 175"),
        d(7, "merge p.6", "C:restatement", "the letter restates the CCE Pb 1274"),
        d((8, 9), "merge p.8", "C:restatement", "the letter restates the DL values at Pb"),
        d(10, "merge p.5", "C:restatement", "p.4 restates the p.5 gas gravity 0.88"),
        d(11, "merge p.4", "C:restatement", "p.5 restates the p.4 field GOR 175"),
        d(15, "keep", "D2", "field GOR during sampling, test_type DST"),
        d(16, "keep; basis+=marked spurious by lab", "Q9", "kept with the lab's spurious mark"),
        d(17, "drop", "Q10", "separator-oil sample check, not "
                                         "reservoir fluid"),
    ],
}


def resolved_text(tag: str) -> str:
    return f"decision {tag} ({DECISIONS_FILE})"


def apply_report(name: str, dry_run: bool) -> tuple[Counter, list[int]]:
    """Write one report's decisions; returns counts by tag and the open item ids."""
    rid = resolve_label_report(name, allow_test=True)
    files = {"reader_a": reader_path(rid, "a"), "reader_b": reader_path(rid, "b")}
    sheet = review_path(rid)
    answers, meta = read_review(sheet)
    changed = [k for k, p in files.items() if meta.get(f"{k}_sha256") != file_sha256(p)]
    if changed:
        raise SystemExit(f"{name}: {changed} changed since {sheet.name} was written")
    c = compare(ExtractionRecord.load(files["reader_a"]), ExtractionRecord.load(files["reader_b"]))
    if {it.item_id for it in c.items} != set(answers):
        raise SystemExit(f"{name}: review sheet rows don't match the comparison")
    settled = set(without_questions(c, prefill(c)))

    by_item: dict[int, Decision] = {}
    for dec in DECISIONS[name]:
        for n in dec.items:
            if n in by_item:
                raise SystemExit(f"{name}: item {n} decided twice")
            if n in settled:
                raise SystemExit(f"{name}: item {n} is already settled by a convention")
            by_item[n] = dec
    open_rows = [it.item_id for it in c.items if it.item_id not in settled]
    missing = sorted(set(open_rows) - set(by_item))
    extra = sorted(set(by_item) - set(open_rows))
    if missing or extra:
        raise SystemExit(f"{name}: open rows without a decision {missing}; "
                         f"decisions for rows that are not open {extra}")

    wb = load_workbook(sheet)
    ws = wb["review"]
    head = [c.value for c in ws[1]]
    col = {h: head.index(h) + 1 for h in ("item_id", ANSWER_COL, RESOLVED_COL, "note")}
    counts: Counter = Counter()
    for r in range(2, ws.max_row + 1):
        n = ws.cell(r, col["item_id"]).value
        if n is None or int(n) not in by_item:
            continue
        dec = by_item[int(n)]
        counts[dec.tag] += 1
        if dec.tag == "OPEN":
            continue
        have = (ws.cell(r, col[ANSWER_COL]).value, ws.cell(r, col[RESOLVED_COL]).value)
        if have == (dec.answer, resolved_text(dec.tag)):
            continue  # written by an earlier run
        if have[0] not in (None, "") or have[1]:
            raise SystemExit(f"{name}: item {n} already has another answer; not overwriting it")
        ws.cell(r, col[ANSWER_COL]).value = dec.answer
        ws.cell(r, col[RESOLVED_COL]).value = resolved_text(dec.tag)
        ws.cell(r, col["note"]).value = dec.why
        ws.cell(r, col[ANSWER_COL]).fill = DECIDED_FILL
    if not dry_run:
        wb.save(sheet)
    opened = [n for n, dec in sorted(by_item.items()) if dec.tag == "OPEN"]
    return counts, opened


def main() -> int:
    p = argparse.ArgumentParser(description="Write Itoro's bulk label decisions into the "
                                            "test review sheets.")
    p.add_argument("--dry-run", action="store_true", help="check and count, write nothing")
    args = p.parse_args()
    total: Counter = Counter()
    for name in DECISIONS:
        counts, opened = apply_report(name, args.dry_run)
        total += counts
        decided = sum(v for k, v in counts.items() if k != "OPEN")
        print(f"{name:10} {decided:4} rows decided, {len(opened):3} open {opened}")
    print("by decision:", dict(sorted(total.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
