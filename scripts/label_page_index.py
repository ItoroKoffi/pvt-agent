#!/usr/bin/env python3
"""
label_page_index.py - which pages of a report Reader A should label.

Prints the OCR page index the agent's coverage check uses
(pvt_agent.agent.coverage.index_pages, imported, not changed): per page the
number of number tokens, whether it looks like a table, the kinds of PVT
terms it mentions, and its heading. Pages marked "*" have a table and at
least one term. It also renders the PNGs of the pages asked for, which
Reader A then reads by eye.

Reader A labels from the PNGs, never from this OCR text; the index only
helps not to miss a table page. Test reports need --test, which works
only after the freeze (labeling.resolve_label_report).

Usage:
  python scripts/label_page_index.py 34/10-7
  python scripts/label_page_index.py 7/8-3 --test --render 5-9
"""

from __future__ import annotations

import argparse
import sys

from pvt_agent.agent.coverage import index_pages
from pvt_agent.labeling import resolve_label_report
from pvt_agent.pages import PageStore


def parse_pages(spec: str) -> list[int]:
    """"3-5,9" -> [3, 4, 5, 9] (1-based)."""
    out: list[int] = []
    for part in spec.split(","):
        lo, _, hi = part.partition("-")
        out += list(range(int(lo), int(hi or lo) + 1))
    return out


def main() -> int:
    p = argparse.ArgumentParser(description="Page index for labeling; renders PNGs.")
    p.add_argument("report", help="report_id or wellbore")
    p.add_argument("--test", action="store_true", help="a test report (after the freeze only)")
    p.add_argument("--render", help="pages to render, e.g. 3-5,9")
    p.add_argument("--only", help="index only these pages, e.g. 30-45 (long reports)")
    args = p.parse_args()

    rid = resolve_label_report(args.report, args.test)
    store = PageStore(allow_test=args.test)
    keep = set(parse_pages(args.only)) if args.only else None
    print(f"{rid}: {store.page_count(rid)} pages")
    for info in index_pages(store.texts(rid)):
        if keep is None or info.page in keep:
            mark = "*" if info.has_targets else " "
            print(f"{mark}{info.page:4d} {info.numbers:4d}  {','.join(info.terms):40s} "
                  f"{info.heading[:90]}")
    for page in parse_pages(args.render) if args.render else []:
        print(f"page {page}: {store.image_path(rid, page)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
