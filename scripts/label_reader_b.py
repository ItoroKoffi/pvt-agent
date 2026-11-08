#!/usr/bin/env python3
"""
label_reader_b.py - Reader B of the double-read labels.

Sends each labeled page of a report to LABEL_CHECK_MODEL with a
transcription prompt (pvt_agent.labeling.READER_B_PROMPT), one call per
page, and saves the values as data/labels/<report_id>.reader_b.json.

  - Pages: by default the pages Reader A labeled (the PVT table pages);
    --pages chooses others. Reader B never sees Reader A's values.
  - Independence: refuses to run if LABEL_CHECK_MODEL is the same model as
    EXTRACTOR_MODEL or DEV_EXTRACTOR_MODEL, because labels checked by the
    model under test would favour that model.
  - Dev reports; test reports only with --test, which needs the freeze
    tag and unchanged agent code (labeling.check_frozen).
  - Prints the key's remaining balance first; reasoning effort is low.
  - Raw replies and rejected items go to runs/label_reader_b/ for
    debugging; that folder is gitignored.

Usage:
  python scripts/label_reader_b.py                      # both dev oil reports
  python scripts/label_reader_b.py 34/10-7
  python scripts/label_reader_b.py 6407/9-1 --pages 5 7
  python scripts/label_reader_b.py --dry-run            # list pages, no calls
  python scripts/label_reader_b.py --test               # all test reports (after the freeze)
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict

from pvt_agent import llm
from pvt_agent.labeling import (
    READER_B_PROMPT,
    parse_reader_b_reply,
    reader_path,
    resolve_label_report,
)
from pvt_agent.pages import PageStore
from pvt_agent.paths import RUNS_DIR
from pvt_agent.schema import ExtractionRecord
from pvt_agent.splits import ids_in, load_splits

DEFAULT_REPORTS = ["34/10-7", "6407/9-1"]  # the two dev oil reports
RAW_DIR = RUNS_DIR / "label_reader_b"


def check_independence() -> str:
    """LABEL_CHECK_MODEL, after checking it differs from the extractors."""
    checker = llm.env("LABEL_CHECK_MODEL")
    for name in ("EXTRACTOR_MODEL", "DEV_EXTRACTOR_MODEL"):
        try:
            other = llm.env(name)
        except llm.LLMConfigError:
            continue
        if checker == other:
            raise SystemExit(f"LABEL_CHECK_MODEL equals {name} ({checker}). Labels must be "
                             "checked by a model other than the one being evaluated.")
    return checker


def default_pages(report_id: str) -> list[int]:
    """Pages Reader A labeled (the PVT table pages of the report)."""
    path = reader_path(report_id, "a")
    if not path.exists():
        raise SystemExit(f"{path.name} not found: run Reader A first or pass --pages")
    return sorted({v.provenance.page for v in ExtractionRecord.load(path).values})


def read_report(report_id: str, pages: list[int], model: str, store: PageStore) -> None:
    """Run Reader B on the given pages of one report and save the record."""
    info = load_splits()[report_id]
    values, rejects = [], []
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    for page in pages:
        png = store.image_path(report_id, page)
        result = llm.chat([llm.image_message(png, READER_B_PROMPT)], model=model,
                          response_format={"type": "json_object"})
        (RAW_DIR / f"{report_id}_page{page}.txt").write_text(result.text or "", encoding="utf-8")
        try:
            got, bad = parse_reader_b_reply(result.text or "", report_id, page)
        except json.JSONDecodeError as exc:
            print(f"  page {page}: reply is not JSON ({exc}); see {RAW_DIR.name}/")
            continue
        values += got
        rejects += bad
        cost = f"${result.cost:.4f}" if result.cost is not None else "cost n/a"
        print(f"  page {page}: {len(got)} values, {len(bad)} rejected, {cost}")

    record = ExtractionRecord(
        report_id=report_id, wellbore=info.wellbore, document_name=info.document_name,
        created_by=f"{model} (reader B, from page PNGs)", values=values,
        notes=f"Reader B, pages {pages}. Raw replies in runs/label_reader_b/.")
    out = reader_path(report_id, "b")
    record.save(out)
    if rejects:
        rej = RAW_DIR / f"{report_id}_rejects.json"
        rej.write_text(json.dumps([asdict(r) for r in rejects], indent=2, default=str))
        print(f"  {len(rejects)} items failed the schema: {rej}")
    print(f"  -> {out.name}: {len(values)} values")


def main() -> int:
    p = argparse.ArgumentParser(description="Reader B: transcribe label pages with LABEL_CHECK_MODEL.")
    p.add_argument("reports", nargs="*",
                   help="report ids or wellbores (default: the two dev oil reports)")
    p.add_argument("--pages", type=int, nargs="+", help="pages to read (default: Reader A's)")
    p.add_argument("--dry-run", action="store_true", help="show what would be sent")
    p.add_argument("--test", action="store_true",
                   help="label test reports (after the freeze only; no names: all of them)")
    args = p.parse_args()
    names = args.reports or (ids_in("test") if args.test else DEFAULT_REPORTS)

    model = check_independence()
    report_ids = [resolve_label_report(r, args.test) for r in names]
    plan = {rid: args.pages or default_pages(rid) for rid in report_ids}
    for rid, pages in plan.items():
        print(f"{rid}: pages {pages}")
    if args.dry_run:
        return 0

    llm.set_run_id("label-reader-b")
    llm.print_balance()
    print(f"Reader B model: {model}")
    # Test pages only with --test, after the freeze (resolve_label_report).
    store = PageStore(allow_test=args.test)
    for rid, pages in plan.items():
        print(rid)
        read_report(rid, pages, model, store)
    llm.print_balance()
    return 0


if __name__ == "__main__":
    sys.exit(main())
