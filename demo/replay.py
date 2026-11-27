#!/usr/bin/env python3
"""
replay.py - step through a saved agent run in the terminal, for presenting.

Reads a run folder (trace.jsonl, summary.json, record.json, and for
error-injection runs perturb.json) and prints, step by step, which tools
the agent called, its stated reason, and what changed in the working
record. Every extraction shows the path of the page image the extractor
saw. At the end it prints the submitted values with their source pages.

Nothing is re-run: no model is called and no page is opened, so a replay
is instant, free, and the same every time.

Usage:
  python demo/replay.py <run id or folder>           # whole run
  python demo/replay.py <run> --pause                # Enter between steps (q quits)
  python demo/replay.py <run> --steps 14-20          # only these steps
  python demo/replay.py <run> --compact              # hide page reads and listings
  python demo/replay.py <run> --score                # mark values against the labels
  python demo/replay.py <run> --rules R7,R4          # run_checks: only these rules' findings
  python demo/replay.py --list                       # the demo runs in demo/runs/

A run id is looked up in demo/runs/ (copies kept in git for the demo)
and then in runs/ (local, gitignored).
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEMO_RUNS = ROOT / "demo" / "runs"
PAGES = ROOT / "data" / "pages"

# Tools whose output is noise in a talk; --compact hides them.
QUIET_TOOLS = {"read_page_text", "list_values", "page_index"}


# --------------------------------------------------------------------------
# Terminal formatting
# --------------------------------------------------------------------------


class Style:
    """ANSI styles, switched off when the output is not a terminal (or --no-color)."""

    def __init__(self, on: bool) -> None:
        self.on = on

    def _w(self, code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.on else text

    def bold(self, t: str) -> str: return self._w("1", t)
    def dim(self, t: str) -> str: return self._w("2", t)
    def red(self, t: str) -> str: return self._w("31", t)
    def green(self, t: str) -> str: return self._w("32", t)
    def yellow(self, t: str) -> str: return self._w("33", t)
    def blue(self, t: str) -> str: return self._w("34", t)
    def cyan(self, t: str) -> str: return self._w("36", t)


def short(text: Any, n: int = 110) -> str:
    """One line, at most n characters."""
    s = " ".join(str(text).split())
    return s if len(s) <= n else s[: n - 1] + "…"


def describe(v: dict[str, Any] | None) -> str:
    """A value as one readable line: property value [unit] TEST p=... (p.N)."""
    if not v:
        return "–"
    p = v.get("pressure") or {}
    cond = f" p={p.get('value'):g} {p.get('unit') or ''}".rstrip() if p.get("value") is not None else ""
    unit = f" [{v['unit_as_printed']}]" if v.get("unit_as_printed") else ""
    val = v.get("value")
    val = f"{val:g}" if isinstance(val, (int, float)) else str(val)
    page = (v.get("provenance") or {}).get("page")
    # Rs and Bo mean different things per residual-oil or per stock-tank
    # barrel, so their basis text is part of the reading.
    basis = f'  basis "{short(v["basis"], 100)}"' if v.get("basis") and v["property"] in (
        "solution_gor", "oil_fvf") else ""
    return f"{v['property']} {val}{unit} {v.get('test_type')}{cond} (p.{page}){basis}"


def diff(before: dict[str, Any], after: dict[str, Any]) -> str:
    """What an update changed, field by field."""
    parts = []
    for f in ("property", "value", "unit_as_printed", "test_type", "pressure", "temperature",
              "basis", "flags", "sample_id"):
        a, b = before.get(f), after.get(f)
        if a != b:
            if f in ("pressure", "temperature"):
                a = f"{a['value']:g} {a.get('unit') or ''}" if a else None
                b = f"{b['value']:g} {b.get('unit') or ''}" if b else None
            elif isinstance(a, float) or isinstance(b, float):
                # A corrupted value carries float noise (0.10095000000000001);
                # show the number as it would be printed.
                a, b = (f"{x:g}" if isinstance(x, float) else x for x in (a, b))
            parts.append(f"{f}: {short(a, 40)} → {short(b, 60)}")
    if (before.get("provenance") or {}).get("page") != (after.get("provenance") or {}).get("page"):
        parts.append(f"page: {before['provenance']['page']} → {after['provenance']['page']}")
    return "; ".join(parts) or "no reading change"


# --------------------------------------------------------------------------
# Loading a run
# --------------------------------------------------------------------------


def find_run(name: str) -> Path:
    """A run folder from a run id or a path."""
    p = Path(name)
    for cand in (p, DEMO_RUNS / name, ROOT / "runs" / name):
        if (cand / "trace.jsonl").exists():
            return cand
    raise SystemExit(f"no run folder with a trace.jsonl for {name!r} (looked in demo/runs/ and runs/)")


def parse(text: Any) -> Any:
    """A trace field: JSON (tool results), a Python repr (arguments) or a value."""
    if not isinstance(text, str):
        return text
    for f in (json.loads, ast.literal_eval):
        try:
            return f(text)
        except (ValueError, SyntaxError):
            pass
    return text


@dataclass
class Run:
    """A saved run: its trace events grouped by step, and its files."""

    folder: Path
    summary: dict[str, Any]
    record: dict[str, Any]
    perturb: dict[str, Any] | None
    steps: dict[int, list[dict[str, Any]]]

    @property
    def report_id(self) -> str:
        return self.summary.get("report_id") or self.record.get("report_id")


def load(folder: Path) -> Run:
    steps: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for line in (folder / "trace.jsonl").read_text().splitlines():
        d = json.loads(line)
        if d.get("type") in ("message", "llm_call", "compacted", "run_start"):
            continue  # model plumbing, not agent actions
        step = d.get("step")
        try:
            step = int(step)
        except (TypeError, ValueError):
            step = max(steps) if steps else 0  # events without a step belong to the last one
        steps[step].append(d)
    read = lambda n: json.loads((folder / n).read_text()) if (folder / n).exists() else None  # noqa: E731
    return Run(folder, read("summary.json") or {}, read("record.json") or {}, read("perturb.json"),
               dict(sorted(steps.items())))


# --------------------------------------------------------------------------
# Printing
# --------------------------------------------------------------------------


def page_png(report_id: str, page: int) -> str:
    png = PAGES / report_id / f"page_{page}.png"
    rel = png.relative_to(ROOT)
    return f"{rel}" + ("" if png.exists() else "  (not rendered on this machine)")


def show_call(e: dict[str, Any], run: Run, s: Style, compact: bool,
              rules: set[str] | None = None) -> list[str]:
    """Lines for one tool call. With `rules`, run_checks shows only the
    findings of those rules (to point at one finding among many)."""
    name, args, res = e["name"], parse(e.get("arguments")) or {}, parse(e.get("result"))
    err = res.get("error") if isinstance(res, dict) else None
    if compact and name in QUIET_TOOLS and not err:
        return []
    head = s.bold(s.cyan(f"  {name}"))
    reason = args.get("reason") if isinstance(args, dict) else None
    out = []
    if name == "extract_from_page":
        tgt = args.get("target")
        if isinstance(tgt, dict):
            tgt = tgt.get("value_id") or ", ".join(f"{k}={v}" for k, v in tgt.items())
        what = f"p.{args.get('page')}" + (s.yellow(f"  targeted reread of {tgt}") if tgt else "")
        if args.get("focus"):
            what += s.dim(f"  focus: {short(args['focus'], 70)}")
        out.append(f"{head} {what}")
        out.append(s.dim(f"      page image: {page_png(run.report_id, int(args.get('page', 0)))}"))
        if isinstance(res, dict) and res.get("candidates"):
            c = res["candidates"]
            noun = "candidate" if len(c) == 1 else "candidates"
            out.append(f"      {len(c)} {noun}: " + s.dim(short(" | ".join(c[:3]), 140)))
    elif name == "add_values":
        added = (res or {}).get("added", {}) if isinstance(res, dict) else {}
        ids = list(added.values())
        span = f"{ids[0]}–{ids[-1]}" if len(ids) > 1 else (ids[0] if ids else "none")
        out.append(f"{head} {len(ids)} value{'s' if len(ids) != 1 else ''} → {span}")
    elif name in ("update_value", "remove_value"):
        out.append(f"{head} {args.get('value_id')}")
    elif name == "run_checks" and isinstance(res, dict) and not err:
        ne, nw = res.get("errors", 0), res.get("warnings", 0)
        out.append(f"{head} → {s.red(f'{ne} error' + ('s' if ne != 1 else ''))}, "
                   f"{s.yellow(f'{nw} warning' + ('s' if nw != 1 else ''))}")
        findings = res.get("findings") or []
        picked = [f for f in findings if f["rule"] in rules][:5] if rules else findings[:3]
        for f in picked:
            col = s.red if f["severity"] == "error" else s.yellow
            out.append(f"      {col(f['rule'])} {short(f['message'], 120)} {s.dim(str(f.get('values', '')))}")
        more = len(findings) - len(picked)
        if more > 0:
            out.append(s.dim(f"      … {more} more findings shown to the agent"
                             + (f"; {res['more']}" if res.get("more") else "")))
    elif name == "submit":
        ok = isinstance(res, dict) and res.get("submitted")
        out.append(f"{head} → " + (s.green(f"submitted {res.get('values')} values, "
                                           f"{res.get('warnings_left', 0)} warnings left") if ok
                                   else s.red(short(err or res, 120))))
    elif name == "read_page_text":
        n = len(res.get("text", "")) if isinstance(res, dict) else 0
        out.append(f"{head} p.{args.get('page')} " + s.dim(f"(OCR text, {n:,} characters)"))
    elif name == "search_report":
        hits = [f"p.{h['page']}" for h in (res or {}).get("hits", [])][:5] if isinstance(res, dict) else []
        out.append(f"{head} \"{short(args.get('query'), 60)}\" → {', '.join(hits)}")
    elif name == "skip_page":
        out.append(f"{head} p.{args.get('page')}")
    elif name == "convert_units":
        out.append(f"{head} {args.get('value')} {args.get('unit')} ({args.get('kind')}) → "
                   f"{short(res, 90)}")
    elif name == "correlation_estimate":
        out.append(f"{head} {args.get('correlation')} {args.get('inputs')} → {short(res, 90)}")
    elif name == "ask_user":
        out.append(f"{head} {s.yellow(short(args.get('question'), 120))} → {short(res, 60)}")
    else:
        out.append(f"{head} {short(args, 90) if args else ''}")
    if reason:
        out.append(f"      {s.dim('reason:')} {short(reason, 120)}")
    if err and name not in ("submit",):
        out.append(f"      {s.red('refused:')} {short(err, 120)}")
    return out


def show_step(step: int, events: list[dict[str, Any]], run: Run, s: Style, compact: bool,
              rules: set[str] | None = None) -> list[str]:
    """Lines for one step: its tool calls, injected corruptions and record changes."""
    lines: list[str] = []
    changes = []
    for e in events:
        t = e["type"]
        if t == "tool_call":
            lines += show_call(e, run, s, compact, rules)
        elif t == "corruption":
            orig, corr = parse(e.get("original")) or {}, parse(e.get("corrupted")) or {}
            lines.append(s.red(f"  ⚡ injected error ({e.get('corruption_type')}): {e.get('candidate')} "
                               f"{orig.get('property')} {e.get('description')}  (p.{e.get('page')})"))
            del corr
        elif t == "record_change":
            changes.append(e["change"] if isinstance(e["change"], dict) else parse(e["change"]))
        elif t == "forced_submit":
            res = parse(e.get("result"))
            lines.append(s.yellow("  harness: step budget used, forced submit → ")
                         + (s.green("accepted") if isinstance(res, dict) and res.get("submitted")
                            else s.red(short((res or {}).get("error", res), 110))))
        elif t == "escalation":
            lines.append(s.yellow(f"  escalation (ask_user in eval mode): {short(e.get('question'), 110)}"))
        elif t == "extraction_failed":
            lines.append(s.red(f"  extraction failed on p.{e.get('page')}: {short(e.get('error'), 90)}"))
    adds = [c for c in changes if c["action"] == "add"]
    for c in adds[:4]:
        lines.append(s.green(f"    + {c['value_id']} {describe(c['after'])}"))
    if len(adds) > 4:
        lines.append(s.green(f"    + … {len(adds) - 4} more values added"))
    for c in changes:
        if c["action"] == "update":
            lines.append(s.yellow(f"    ~ {c['value_id']} {diff(c['before'], c['after'])}"))
        elif c["action"] == "remove":
            lines.append(s.red(f"    - {c['value_id']} removed: {describe(c['before'])}"))
    if lines:
        lines.insert(0, s.bold(f"── step {step} " + "─" * 60))
    return lines


def header(run: Run, s: Style) -> list[str]:
    sm, models = run.summary, run.summary.get("models") or {}
    kind = "error-injection run" if run.perturb else "clean run"
    out = [s.bold(f"Run {run.folder.name}  ({kind})"),
           f"  report   {run.report_id}",
           f"  models   agent {models.get('agent', '?')}, extractor {models.get('extractor_configured', '?')}",
           f"  ended    {sm.get('status')} after {sm.get('steps')} of {sm.get('max_steps')} steps, "
           f"{sm.get('values')} values, ${float(sm.get('cost_usd') or 0):.3f}"]
    if run.perturb:
        st = run.perturb["settings"]
        out.append(f"  injected {st.get('corrupted')} errors into first readings "
                   f"(seed {st.get('seed')}, share {st.get('share')})")
    return out + [""]


def final_table(run: Run, s: Style, score_it: bool, limit: int) -> list[str]:
    """The submitted values, with source pages (and label marks with --score)."""
    values = run.record.get("values") or []
    marks: dict[int, str] = {}
    if score_it:
        sys.path.insert(0, str(ROOT / "src"))
        from pvt_agent.eval.score import score
        from pvt_agent.labeling import final_path
        from pvt_agent.schema import ExtractionRecord
        rec = ExtractionRecord.model_validate(run.record)
        gold = ExtractionRecord.load(final_path(run.report_id))
        sc = score(rec, gold)
        for p in sc.pairs:
            marks[p.pred] = s.green("✓") if p.value_ok and p.unit_ok else s.yellow("~ unit") \
                if p.value_ok else s.red("✗ value")
        for i in sc.extra:
            marks[i] = s.dim("not labeled")
        m = sc.overall.metrics()
    out = [s.bold(f"Submitted record: {len(values)} values"), ""]
    head = f"  {'#':>3}  {'property':<26} {'value':>10}  {'unit':<14} {'test':<10} {'pressure':<14} page"
    out += [s.bold(head + ("  label" if score_it else ""))]
    by_page = defaultdict(int)
    for i, v in enumerate(values):
        by_page[(v.get("provenance") or {}).get("page")] += 1
        if i >= limit:
            continue
        p = v.get("pressure") or {}
        pr = f"{p['value']:g} {p.get('unit') or ''}" if p.get("value") is not None else ""
        val = v.get("value")
        val = f"{val:g}" if isinstance(val, (int, float)) else str(val)
        line = (f"  {i + 1:>3}  {v['property']:<26} {val:>10}  {short(v.get('unit_as_printed') or '', 14):<14} "
                f"{v['test_type']:<10} {short(pr, 14):<14} p.{(v.get('provenance') or {}).get('page')}")
        out.append(line + (f"  {marks.get(i, '')}" if score_it else ""))
    if len(values) > limit:
        out.append(s.dim(f"  … {len(values) - limit} more (use --max-values)"))
    out.append("")
    out.append("  values per source page: " + ", ".join(f"p.{p}: {n}" for p, n in sorted(
        by_page.items(), key=lambda kv: (kv[0] is None, kv[0] or 0))))
    if score_it:
        out.append(f"  against the labels: recall {m['completeness']:.1%}, precision {m['precision']:.1%}, "
                   f"value {m['value_accuracy']:.1%}, unit {m['unit_accuracy']:.1%}, page "
                   f"{m['provenance_accuracy']:.1%}")
    return out


def parse_steps(text: str | None) -> tuple[int, int]:
    if not text:
        return 0, 10**6
    a, _, b = text.partition("-")
    return int(a), int(b or a)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Step through a saved agent run.")
    ap.add_argument("run", nargs="?", help="run id (demo/runs/ or runs/) or a run folder")
    ap.add_argument("--pause", action="store_true", help="wait for Enter between steps (q to quit)")
    ap.add_argument("--steps", help="only these steps, e.g. 14-20 or 16")
    ap.add_argument("--compact", action="store_true", help="hide page reads, listings and the page index")
    ap.add_argument("--score", action="store_true", help="mark submitted values against the labels")
    ap.add_argument("--rules", help="run_checks shows only these rules' findings, e.g. R7,R4")
    ap.add_argument("--max-values", type=int, default=40, help="rows in the final table (default 40)")
    ap.add_argument("--no-table", action="store_true", help="skip the final table")
    ap.add_argument("--no-color", action="store_true")
    ap.add_argument("--list", action="store_true", help="list the runs in demo/runs/")
    args = ap.parse_args(argv)
    s = Style(sys.stdout.isatty() and not args.no_color)

    if args.list or not args.run:
        notes = json.loads((DEMO_RUNS / "index.json").read_text()) if (DEMO_RUNS / "index.json").exists() else {}
        for d in sorted(DEMO_RUNS.glob("*/trace.jsonl")):
            print(f"{d.parent.name:34} {notes.get(d.parent.name, '')}")
        return 0

    run = load(find_run(args.run))
    print("\n".join(header(run, s)))
    lo, hi = parse_steps(args.steps)
    for step, events in run.steps.items():
        if not lo <= step <= hi:
            continue
        rules = set(args.rules.upper().split(",")) if args.rules else None
        lines = show_step(step, events, run, s, args.compact, rules)
        if not lines:
            continue
        print("\n".join(lines))
        if args.pause and sys.stdin.isatty():
            if input(s.dim("  [Enter] next step, q quits ")).strip().lower() == "q":
                return 0
    if not args.no_table:
        print()
        print("\n".join(final_table(run, s, args.score, args.max_values)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
