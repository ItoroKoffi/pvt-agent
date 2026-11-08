#!/usr/bin/env python3
"""
compare_labels.py - compare Reader A and Reader B and write the review sheet.

For each report with both reader files, matches values by property +
test type + pressure (see pvt_agent.labeling), accepts agreement within
rounding, and writes data/labels/<report_id>.review.xlsx with one row per
item for Itoro:
  - value or unit disagreements,
  - values only one reader found,
  - agreed values that fail an R1-R10 check (errors and warnings).
Each row shows both readings, the page, the PNG path (a link) and a
"correct_value" column. Rows that one of Itoro's labeling conventions
settles (data/labels/CONVENTIONS.md, pvt_agent.label_conventions) are
pre-filled, in green, with the convention named in "resolved_by"; the
rest are blank (yellow) for Itoro. The "meta" sheet stores hashes of the
reader files, so finalize_labels.py can refuse a sheet made from other files.

No model calls.

Usage:
  python scripts/compare_labels.py               # both dev oil reports
  python scripts/compare_labels.py --test        # all test reports (after the freeze)
  python scripts/compare_labels.py 34/10-7
  python scripts/compare_labels.py --force       # overwrite a sheet that has answers
"""

from __future__ import annotations

import argparse
import sys

from collections import Counter

from pvt_agent.label_conventions import prefill
from pvt_agent.labeling import (
    ANSWER_COL,
    Prefill,
    compare,
    read_review,
    reader_path,
    resolve_label_report,
    review_path,
    without_questions,
    write_review,
)
from pvt_agent.splits import ids_in
from pvt_agent.schema import ExtractionRecord


def itoro_answers(answers: dict[int, dict], prefills: dict[int, Prefill]) -> list[int]:
    """Rows whose answer is not the one a convention would pre-fill:
    Itoro typed or changed it, so it must not be overwritten."""
    out = []
    for n, a in answers.items():
        text = "" if a[ANSWER_COL] is None else str(a[ANSWER_COL]).strip()
        if text and (n not in prefills or text != prefills[n].answer):
            out.append(n)
    return out

DEFAULT_REPORTS = ["34/10-7", "6407/9-1"]


def main() -> int:
    p = argparse.ArgumentParser(description="Compare Reader A and B; write the review sheet.")
    p.add_argument("reports", nargs="*")
    p.add_argument("--force", action="store_true",
                   help="overwrite a review sheet even if it already has answers")
    p.add_argument("--test", action="store_true",
                   help="label test reports (after the freeze only; no names: all of them)")
    args = p.parse_args()
    names = args.reports or (ids_in("test") if args.test else DEFAULT_REPORTS)

    status = 0
    for name in names:
        rid = resolve_label_report(name, args.test)
        files = {"reader_a": reader_path(rid, "a"), "reader_b": reader_path(rid, "b")}
        missing = [f.name for f in files.values() if not f.exists()]
        if missing:
            print(f"{rid}: missing {missing}; skipped")
            status = 1
            continue
        c = compare(ExtractionRecord.load(files["reader_a"]),
                    ExtractionRecord.load(files["reader_b"]))
        prefills = without_questions(c, prefill(c))  # questions are for Itoro
        out = review_path(rid)
        if out.exists() and not args.force:
            answers, _ = read_review(out)
            typed = itoro_answers(answers, prefills)
            if typed:
                print(f"{out.name} has {len(typed)} answers of yours (rows {typed[:10]}...); "
                      "not overwritten (use --force)")
                status = 1
                continue

        write_review(c, out, files, prefills)
        n = c.counts()
        print(f"{rid}: A {len(c.a.values)} values, B {len(c.b.values)} values, "
              f"{n['agreed_pairs']} agreed pairs")
        print("  review items: " + ", ".join(f"{k} {v}" for k, v in n.items() if k != "agreed_pairs"))
        left = Counter(it.kind for it in c.items if it.item_id not in prefills)
        print(f"  pre-filled by convention: {len(prefills)}; left for Itoro: {sum(left.values())} "
              f"({', '.join(f'{k} {v}' for k, v in left.items()) or 'none'})")
        print(f"  -> {out}")
    return status


if __name__ == "__main__":
    sys.exit(main())
