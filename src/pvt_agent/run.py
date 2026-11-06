"""
Run the PVT agent on one report.

    python -m pvt_agent.run --report 34/10-7 --mode eval
    python -m pvt_agent.run --report 222_34_10_7_PVT_Analysis_Of_Bottom_Hole_Sample --mode interactive
    python -m pvt_agent.run --report 34/10-7 --mode eval --final     # EXTRACTOR_MODEL

The report can be given by report_id or wellbore. Test reports are refused
unless --allow-test is passed, which only the final evaluation may do
(CLAUDE.md, the split rule). The key's balance is printed before and
after, since the run makes paid calls. If final labels exist for the
report (data/labels/<report_id>.json), the run is scored against them.

Output: runs/<run_id>/trace.jsonl, record.json, summary.json (and
score.json when scored).
"""

from __future__ import annotations

import argparse
import json
import sys

from pvt_agent import llm
from pvt_agent.agent.harness import DEFAULT_MAX_COST, DEFAULT_MAX_STEPS, RunConfig, run_agent
from pvt_agent.eval.score import score
from pvt_agent.labeling import final_path
from pvt_agent.pages import PageStore
from pvt_agent.schema import ExtractionRecord
from pvt_agent.splits import SplitViolationError, load_splits


def resolve_report(name: str, allow_test: bool) -> str:
    """report_id for a report id or wellbore; refuses test reports unless allowed."""
    splits = load_splits()
    matches = [rid for rid, info in splits.items() if name in (rid, info.wellbore)]
    if len(matches) != 1:
        raise SystemExit(f"{name!r} matches {len(matches)} reports; give the report_id")
    rid = matches[0]
    if splits[rid].split != "dev" and not allow_test:
        raise SplitViolationError(f"{rid} is a {splits[rid].split} report; only the final "
                                  "evaluation may run on it (--allow-test)")
    return rid


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Run the PVT agent on one report.")
    p.add_argument("--report", required=True, help="report_id or wellbore")
    p.add_argument("--mode", choices=["interactive", "eval"], default="eval")
    p.add_argument("--final", action="store_true", help="use EXTRACTOR_MODEL (final evaluation)")
    p.add_argument("--allow-test", action="store_true", help="allow a test report (final evaluation only)")
    p.add_argument("--max-steps", type=int, default=DEFAULT_MAX_STEPS)
    p.add_argument("--max-cost", type=float, default=DEFAULT_MAX_COST, help="USD per run")
    args = p.parse_args(argv)

    rid = resolve_report(args.report, args.allow_test)
    info = load_splits()[rid]
    llm.set_final_mode(args.final)
    llm.print_balance()
    store = PageStore(allow_test=args.allow_test)
    print(f"agent {llm.env('AGENT_MODEL')}, extractor {llm.extractor_model()}"
          f"{'' if args.final else ' (falls back to EXTRACTOR_MODEL if rate-limited)'}")
    result = run_agent(rid, store, RunConfig(args.mode, args.max_steps, args.max_cost),
                       wellbore=info.wellbore, document_name=info.document_name)
    print(f"{result.status} after {result.steps} steps, ${result.cost:.4f}, "
          f"{len(result.record.values)} values -> {result.run_dir}")

    labels = final_path(rid)
    if labels.exists():
        s = score(result.record, ExtractionRecord.load(labels))
        (result.run_dir / "score.json").write_text(json.dumps(s.summary(), indent=2))
        print(s.table())
    llm.print_balance()
    return 0 if result.status == "submitted" else 1


if __name__ == "__main__":
    sys.exit(main())
