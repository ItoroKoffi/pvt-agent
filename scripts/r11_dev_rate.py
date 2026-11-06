"""
How often rule R11 (OCR cross-check) fires on the dev labels.

The labels are correct values, so every R11 warning here is a false alarm
caused by the OCR layer; this is the number to keep small when tuning
validation/ocr_match.py and config.r11_min_page_coverage. Dev reports only
(the split rule): PageStore refuses test reports anyway.

Usage: python scripts/r11_dev_rate.py [-v]
"""

from __future__ import annotations

import sys
from dataclasses import replace

from pvt_agent.pages import PageStore
from pvt_agent.paths import LABELS_DIR
from pvt_agent.schema import ExtractionRecord
from pvt_agent.splits import ids_in
from pvt_agent.validation.config import DEFAULT_THRESHOLDS
from pvt_agent.validation.rules import Severity, r11_ocr_cross_check, run_checks


def main(verbose: bool) -> None:
    """Print R11 warnings and skipped pages per labeled dev report."""
    store = PageStore()
    # Every extraction method: label values count as readings to check here.
    cfg = replace(DEFAULT_THRESHOLDS, r11_methods=("vision", "manual", "ocr_text"))
    for rid in ids_in("dev"):
        path = LABELS_DIR / f"{rid}.json"
        if not path.exists():
            print(f"{rid}: no labels")
            continue
        rec = ExtractionRecord.model_validate_json(path.read_text())
        results = run_checks(rec, cfg, rules=[r11_ocr_cross_check],
                             ocr=lambda page, rid=rid: store.text(rid, page)).results
        warns = [r for r in results if r.severity == Severity.WARN]
        skipped = [r for r in results if r.severity == Severity.INFO]
        n = len(rec.values)
        unchecked = sum(len(r.values) for r in skipped)
        print(f"{rid}: R11 warns on {len(warns)} of {n} values ({len(warns) / n:.1%}); "
              f"{len(skipped)} pages skipped ({unchecked} values unchecked)")
        if verbose:
            for r in skipped + warns:
                print(f"    {r.severity.value:4} {r.message[:110]}")


if __name__ == "__main__":
    main("-v" in sys.argv)
