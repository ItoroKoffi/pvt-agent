#!/usr/bin/env python3
"""
reader_a_build.py - expand Reader A's compact transcription into the label
format: data/labels/reader_a_src/<report_id>.json -> <report_id>.reader_a.json.

Reader A (Claude, by eye from the page PNGs) wrote the test reports in a
compact form, one line per printed table row, instead of one JSON object
per value: a test report has 100-250 values, and writing every field of
every value by hand invites copy slips (the dev reports were written in
full). The expansion is mechanical. Each value gets the table's page,
title, test type, sample and temperature, the row's pressure and the
column's property, unit and basis, and the printed row as its raw
snippet. The reading itself is in the source file, which stays in git
next to the labels.

Source format (JSON):

  {"report_id": "...", "lab": "...", "report_date": "...", "fluid_type": "oil",
   "notes": "...",
   "tables": [
     {"page": 9, "table": "DIFFERENTIAL VAPORIZATION AT 225 F", "test": "DL",
      "sample": "cyl 123", "T": "225 °F", "P": "psig",
      "cols": ["solution_gor||(1) scf per bbl residual oil", "oil_fvf||(2) ...",
               "oil_density|gm/cc|", "-"],
      "flags": [],
      "rows": ["5000 - 1.456 0.7123 -", ["2000 512 1.40 0.72 0.9", {"flags": ["calculated"]}]]}],
   "values": [
     {"page": 4, "table": "SUMMARY", "prop": "bubble_point_pressure", "v": 2150,
      "unit": "psig", "test": "CCE", "T": "225 °F", "P": null, "basis": null,
      "sample": null, "snippet": "Saturation pressure 2150 psig", "flags": [], "also": []}]}

  cols   "property|unit|basis[|flag]" per printed column after the pressure
         column, in order; "-" for a column that is not labeled; an empty
         unit means none printed (null). A flag named in "col_flags" (e.g.
         "DUAL") adds that text to every value of the column.
  star   basis note for cells printed with a "*" footnote mark.
  P      the row-pressure unit as printed; the row's first token is then
         its pressure. Omit it for a table without a pressure column.
  rows   the printed row: one token per column, "-" for a blank cell;
         parentheses and a trailing "*" around a number are allowed.
         Optional per-row overrides: flags, basis (appended), also (other
         pages printing the row's values), T, P (a
         fixed pressure, "1 atm", for a row whose pressure cell is not a
         number, e.g. "atm"), sample, test.
  T, P   "<number> <unit as printed>".

Usage:
  python scripts/reader_a_build.py data/labels/reader_a_src/<report_id>.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from pvt_agent.labeling import reader_path
from pvt_agent.schema import ExtractionRecord, PVTValue
from pvt_agent.splits import load_splits

CREATED_BY = "claude-opus-5-5 (reader A, from page PNGs)"


def quantity(text: str | list | None) -> dict[str, Any] | None:
    """"225 °F" -> {"value": 225.0, "unit": "°F"}; None stays None."""
    if text is None:
        return None
    number, _, unit = str(text).strip().partition(" ")
    return {"value": float(number), "unit": unit.strip()}


def number(token: str) -> float:
    """A printed number token; "1.95x10-4", "1.95E-04" and "1.95-04" all work."""
    t = token.strip("()*").replace("x10-", "E-").replace("x10", "E").replace(",", "")
    # Mantissa-exponent without the "E", as printed by some labs: "0.8994-04".
    t = re.sub(r"^(\d+\.\d+)([-+]\d\d)$", r"\1E\2", t)
    return float(t)


def value(file: str, page: int, table: str | None, prop: str, v: float | None,
          unit: str | None, test: str, pressure: dict | None, temperature: dict | None,
          basis: str | None, sample: str | None, snippet: str, flags: list[str],
          also: list[int] | None = None) -> PVTValue:
    """One label value, validated by the schema."""
    return PVTValue.model_validate({
        "property": prop, "value": v, "unit_as_printed": unit or None, "test_type": test,
        "pressure": pressure, "temperature": temperature, "basis": basis or None,
        "sample_id": sample, "flags": flags,
        "provenance": {"file": file, "page": page, "table_label": table,
                       "raw_snippet": snippet, "extraction_method": "vision",
                       "also_on_pages": also or []}})


def expand_table(file: str, t: dict[str, Any]) -> list[PVTValue]:
    """Every labeled cell of one table."""
    cols = [None if c == "-" else c.split("|", 3) for c in t["cols"]]
    col_flags = t.get("col_flags", {})
    out = []
    for row in t["rows"]:
        text, over = (row, {}) if isinstance(row, str) else (row[0], row[1])
        tokens = text.split()
        pressure = None
        if over.get("P"):
            pressure = quantity(over["P"])
            tokens = tokens[1:] if t.get("P") else tokens
        elif t.get("P"):
            pressure = {"value": number(tokens[0]), "unit": t["P"]}
            tokens = tokens[1:]
        elif t.get("fixed_P"):
            pressure = quantity(t["fixed_P"])
        if len(tokens) != len(cols):
            raise ValueError(f"p.{t['page']} {t['table']!r}: row {text!r} has {len(tokens)} "
                             f"cells for {len(cols)} columns")
        for col, tok in zip(cols, tokens):
            if col is None or tok == "-":
                continue
            prop, unit, basis, flag = (col + ["", "", ""])[:4]
            flags = t.get("flags", []) + over.get("flags", [])
            if flag:
                flags = flags + [col_flags[flag]]
            if tok.endswith("*"):
                basis = f"{basis}; {t['star']}" if basis else t["star"]
            if over.get("basis"):
                basis = f"{basis}; {over['basis']}" if basis else over["basis"]
            out.append(value(file, t["page"], t.get("table"), prop, number(tok), unit,
                             over.get("test", t["test"]), pressure,
                             quantity(over.get("T", t.get("T"))), basis,
                             over.get("sample", t.get("sample")), text, flags,
                             over.get("also")))
    return out


def build(src: dict[str, Any]) -> ExtractionRecord:
    """The Reader A record described by one source file."""
    rid = src["report_id"]
    info = load_splits()[rid]
    values: list[PVTValue] = []
    for t in src.get("tables", []):
        values += expand_table(info.file, t)
    for v in src.get("values", []):
        values.append(value(info.file, v["page"], v.get("table"), v["prop"], v["v"],
                            v.get("unit"), v.get("test", "UNKNOWN"), quantity(v.get("P")),
                            quantity(v.get("T")), v.get("basis"), v.get("sample"),
                            v["snippet"], v.get("flags", []), v.get("also")))
    values.sort(key=lambda x: x.provenance.page or 0)  # stable: table order kept per page
    return ExtractionRecord(report_id=rid, wellbore=info.wellbore,
                            document_name=info.document_name, lab=src.get("lab"),
                            report_date=src.get("report_date"),
                            fluid_type=src.get("fluid_type"), created_by=CREATED_BY,
                            notes=src.get("notes"), values=values)


def main() -> int:
    p = argparse.ArgumentParser(description="Reader A source -> <report_id>.reader_a.json")
    p.add_argument("sources", nargs="+", type=Path)
    args = p.parse_args()
    for path in args.sources:
        record = build(json.loads(path.read_text(encoding="utf-8")))
        out = reader_path(record.report_id, "a")
        record.save(out)
        pages = sorted({v.provenance.page for v in record.values})
        print(f"{record.report_id}: {len(record.values)} values on pages {pages} -> {out.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
