#!/usr/bin/env python3
"""
compare_labels.py - compare Reader A and Reader B and write the review sheet.

For each dev report with both reader files, matches values by property +
test type + pressure (see pvt_agent.labeling), accepts agreement within
rounding, and writes data/labels/<report_id>.review.xlsx with one row per
item for Itoro:
  - value or unit disagreements,
  - values only one reader found,
  - agreed values that fail an R1-R10 check (errors and warnings).
Each row shows both readings, the page, the PNG path (a link) and a blank
"correct_value" column. The "meta" sheet stores hashes of the reader
files, so finalize_labels.py can refuse a sheet made from other files.

No model calls.

Usage:
  python scripts/compare_labels.py               # both dev oil reports
  python scripts/compare_labels.py 34/10-7
  python scripts/compare_labels.py --force       # overwrite a sheet that has answers
"""

from __future__ import annotations

import argparse
import sys

from pvt_agent.labeling import (
    ANSWER_COL,
    compare,
    read_review,
    reader_path,
    resolve_dev_report,
    review_path,
    write_review,
)
from pvt_agent.schema import ExtractionRecord

DEFAULT_REPORTS = ["34/10-7", "6407/9-1"]


def main() -> int:
    p = argparse.ArgumentParser(description="Compare Reader A and B; write the review sheet.")
    p.add_argument("reports", nargs="*", default=DEFAULT_REPORTS)
    p.add_argument("--force", action="store_true",
                   help="overwrite a review sheet even if it already has answers")
    args = p.parse_args()

    status = 0
    for name in args.reports:
        rid = resolve_dev_report(name)
        files = {"reader_a": reader_path(rid, "a"), "reader_b": reader_path(rid, "b")}
        missing = [f.name for f in files.values() if not f.exists()]
        if missing:
            print(f"{rid}: missing {missing}; skipped")
            status = 1
            continue
        out = review_path(rid)
        if out.exists() and not args.force:
            answers, _ = read_review(out)
            if any(a[ANSWER_COL] not in (None, "") for a in answers.values()):
                print(f"{out.name} already has answers; not overwritten (use --force)")
                status = 1
                continue

        c = compare(ExtractionRecord.load(files["reader_a"]),
                    ExtractionRecord.load(files["reader_b"]))
        write_review(c, out, files)
        n = c.counts()
        print(f"{rid}: A {len(c.a.values)} values, B {len(c.b.values)} values, "
              f"{n['agreed_pairs']} agreed pairs")
        print("  review items: " + ", ".join(f"{k} {v}" for k, v in n.items() if k != "agreed_pairs"))
        print(f"  -> {out}")
    return status


if __name__ == "__main__":
    sys.exit(main())
