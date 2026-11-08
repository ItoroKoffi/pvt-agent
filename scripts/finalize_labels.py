#!/usr/bin/env python3
"""
finalize_labels.py - merge the double read and Itoro's review answers into
the final labels, data/labels/<report_id>.json.

  - Rebuilds the comparison from the reader files (deterministic) and
    refuses if they changed since the review sheet was written.
  - Agreed values: Reader A's fields, the more precisely printed number,
    label_source = double_read_agreed.
  - Answered review items: label_source = adjudicated_by_itoro, whether
    Itoro typed the answer or one of Itoro's conventions pre-filled it
    (column resolved_by; data/labels/CONVENTIONS.md), or by one of Itoro's
    bulk decisions for the test reports ("decision ..." in resolved_by;
    data/labels/LABEL_DECISIONS_TEST.md). Answers: a number, a
    unit (unit rows), "a"/"b", "keep", "drop", "merge p.N", or blank
    (rule-flag rows only: keep the agreed value), optionally followed by
    field changes such as "; temperature=60 °F" (see the sheet's meta tab).
  - Applies the conventions that hold for every value
    (label_conventions.apply_record_conventions: reservoir conditions
    have test_type UNKNOWN; DL residual oil is oil_density).
  - Warns about a row whose answer differs from its convention but still
    names it in resolved_by (the answer is used; the label is stale).
  - Stops and lists the item ids that still need an answer.
  - Runs scripts/check_labels.py on the written file.

Usage:
  python scripts/finalize_labels.py               # both dev oil reports
  python scripts/finalize_labels.py --test        # all test reports (after the freeze)
  python scripts/finalize_labels.py 6407/9-1
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter

import check_labels
from pvt_agent import llm
from pvt_agent.label_conventions import apply_record_conventions, prefill
from pvt_agent.labeling import (
    ANSWER_COL,
    RESOLVED_COL,
    UnresolvedError,
    compare,
    file_sha256,
    final_path,
    finalize,
    read_review,
    reader_path,
    resolve_label_report,
    review_path,
    without_questions,
)
from pvt_agent.splits import ids_in
from pvt_agent.schema import ExtractionRecord

DEFAULT_REPORTS = ["34/10-7", "6407/9-1"]


def finalize_report(rid: str) -> bool:
    """Write the final label file for one report; False if it can't yet."""
    files = {"reader_a": reader_path(rid, "a"), "reader_b": reader_path(rid, "b")}
    sheet = review_path(rid)
    if not sheet.exists():
        print(f"{rid}: no review sheet; run scripts/compare_labels.py first")
        return False
    answers, meta = read_review(sheet)
    changed = [k for k, p in files.items() if meta.get(f"{k}_sha256") != file_sha256(p)]
    if changed:
        print(f"{rid}: {changed} changed since {sheet.name} was written; "
              "rerun compare_labels.py (answers would not line up)")
        return False

    c = compare(ExtractionRecord.load(files["reader_a"]), ExtractionRecord.load(files["reader_b"]))
    if {it.item_id for it in c.items} != set(answers):
        print(f"{rid}: review sheet rows don't match the comparison; rerun compare_labels.py")
        return False
    prefills = without_questions(c, prefill(c))
    by_convention, by_decision, stale = 0, 0, []
    for n, a in answers.items():
        resolved = str(a.get(RESOLVED_COL) or "")
        if resolved.startswith("decision "):  # apply_label_decisions.py (test reports)
            by_decision += 1
        elif resolved:
            text = "" if a[ANSWER_COL] is None else str(a[ANSWER_COL]).strip()
            if n in prefills and text == prefills[n].answer:
                by_convention += 1
            else:
                stale.append(n)
    print(f"{rid}: {by_convention} rows answered by convention, {by_decision} by Itoro's bulk "
          f"decisions, {len(answers) - by_convention - by_decision} by Itoro directly "
          "(or blank rule flags)")
    if stale:
        print(f"  note: rows {stale} name a convention in resolved_by but their answer differs "
              "from it; using the answer as written")
    try:
        model_b = llm.env("LABEL_CHECK_MODEL")
    except llm.LLMConfigError:
        model_b = "reader B"
    try:
        record = finalize(c, answers, created_by=f"double read: claude-opus-5-5 + {model_b}; "
                                                 "adjudicated by Itoro")
    except UnresolvedError as exc:
        print(f"{rid}: not finalized: {exc}")
        return False

    record, changed = apply_record_conventions(record)
    for name, n in changed.items():
        if n:
            print(f"  {name}: {n} values changed")
    out = final_path(rid)
    record.save(out)
    sources = Counter(v.label_source.value for v in record.values)
    print(f"{rid}: {len(record.values)} values -> {out.name} ({dict(sources)})")
    return check_labels.main([str(out)]) == 0


def main() -> int:
    p = argparse.ArgumentParser(description="Write final labels from the double read and review.")
    p.add_argument("reports", nargs="*")
    p.add_argument("--test", action="store_true",
                   help="label test reports (after the freeze only; no names: all of them)")
    args = p.parse_args()
    names = args.reports or (ids_in("test") if args.test else DEFAULT_REPORTS)
    ok = [finalize_report(resolve_label_report(r, args.test)) for r in names]
    return 0 if all(ok) else 1


if __name__ == "__main__":
    sys.exit(main())
