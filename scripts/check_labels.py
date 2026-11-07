#!/usr/bin/env python3
"""
check_labels.py - validate hand-label files in data/labels/.

For every data/labels/*.json (TEMPLATE.json is skipped) it checks:
  - the file parses as an ExtractionRecord (pvt_agent.schema), so field
    names, enum values, finite numbers and the DL/CCE pressure rule are OK;
  - report_id matches the file name and is listed in data/splits.json.
    Reader files (<report_id>.reader_a.json, .reader_b.json) are named by
    the part before the first dot;
  - in a final label file (<report_id>.json) every value has a
    label_source, and in a reader file none does;
  - every value has a provenance page (the schema allows none only for
    baseline output), and that page exists in the report (page count
    only, read from the PDF in data/ocr/; no page content is opened).

Also re-exports data/labels/extraction_record.schema.json from the pydantic
model, for editor autocomplete.

Usage:
  python scripts/check_labels.py                      # every label file
  python scripts/check_labels.py data/labels/X.json   # only these files
Exit code 1 if any label file has a problem.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pymupdf
from pydantic import ValidationError

from pvt_agent.paths import LABELS_DIR, OCR_DIR
from pvt_agent.schema import ExtractionRecord
from pvt_agent.splits import load_splits

SCHEMA_PATH = LABELS_DIR / "extraction_record.schema.json"


def json_schema_text() -> str:
    """The ExtractionRecord JSON Schema as written to SCHEMA_PATH."""
    return json.dumps(ExtractionRecord.model_json_schema(), indent=2, ensure_ascii=False) + "\n"


def check(path: Path, splits: dict) -> list[str]:
    """Problems found in one label file (empty list = OK)."""
    try:
        rec = ExtractionRecord.load(path)
    except ValidationError as exc:
        return [f"schema: {e['loc']}: {e['msg']}" for e in exc.errors()]

    problems = []
    name_id, _, kind = path.name.removesuffix(".json").partition(".")
    if rec.report_id != name_id:
        problems.append(f"report_id {rec.report_id!r} != file name {name_id!r}")
    sourced = [i for i, v in enumerate(rec.values) if v.label_source is not None]
    if not kind and len(sourced) < len(rec.values):
        problems.append(f"{len(rec.values) - len(sourced)} values have no label_source "
                        "(final labels come from scripts/finalize_labels.py)")
    if kind and sourced:
        problems.append(f"values{sourced[:5]}: label_source is only for final label files")
    unpaged = [i for i, v in enumerate(rec.values) if v.provenance.page is None]
    if unpaged:
        problems.append(f"values{unpaged[:5]}: no provenance page (labels always need one)")
    if rec.report_id not in splits:
        problems.append(f"{rec.report_id!r} is not in data/splits.json")
    pdf = OCR_DIR / f"{rec.report_id}.pdf"
    if pdf.exists():
        with pymupdf.open(pdf) as doc:
            n = doc.page_count
        for i, v in enumerate(rec.values):
            if v.provenance.page is not None and v.provenance.page > n:
                problems.append(f"values[{i}]: page {v.provenance.page} > {n} pages")
    else:
        problems.append(f"{pdf.name} not in data/ocr/; page numbers not checked")
    return problems


def main(argv: list[str] | None = None) -> int:
    """Check the given label files, or all of them; 1 if any has a problem."""
    SCHEMA_PATH.write_text(json_schema_text(), encoding="utf-8")
    splits = load_splits()
    args = sys.argv[1:] if argv is None else argv
    files = [Path(a) for a in args] or sorted(
        p for p in LABELS_DIR.glob("*.json")
        if p.name not in {"TEMPLATE.json", SCHEMA_PATH.name})
    if not files:
        print("No label files yet (data/labels/<report_id>.json).")
        return 0

    bad = 0
    for path in files:
        problems = check(path, splits)
        n_values = len(json.loads(path.read_text()).get("values", []))
        status = "OK" if not problems else "PROBLEMS"
        print(f"{status:8} {path.name} ({n_values} values)")
        for p in problems:
            print(f"         - {p}")
        bad += bool(problems)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
