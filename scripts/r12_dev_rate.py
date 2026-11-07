"""
How often rule R12 (table consistency) fires on the dev labels.

The labels are correct values, so every R12 warning here is a false alarm:
a table whose values legitimately differ in unit or basis (e.g. a residual
oil row printed in another unit). Dev reports only (the split rule); no
page content is opened, only the label files.

Usage: python scripts/r12_dev_rate.py [-v]
"""

from __future__ import annotations

import sys

from pvt_agent.paths import LABELS_DIR
from pvt_agent.schema import ExtractionRecord
from pvt_agent.splits import ids_in
from pvt_agent.validation.rules import r12_table_consistency, run_checks


def main(verbose: bool) -> None:
    """Print R12 warnings per labeled dev report, and the total."""
    total = warned = 0
    for rid in ids_in("dev"):
        path = LABELS_DIR / f"{rid}.json"
        if not path.exists():
            print(f"{rid}: no labels")
            continue
        rec = ExtractionRecord.model_validate_json(path.read_text())
        results = run_checks(rec, rules=[r12_table_consistency]).results
        n = len(rec.values)
        total, warned = total + n, warned + len(results)
        print(f"{rid}: R12 warns on {len(results)} of {n} values ({len(results) / n:.1%})")
        if verbose:
            for r in results:
                print(f"    {r.message[:140]}")
    if total:
        print(f"both: {warned} of {total} ({warned / total:.1%})")


if __name__ == "__main__":
    main("-v" in sys.argv)
