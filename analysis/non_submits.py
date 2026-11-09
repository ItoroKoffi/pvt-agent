"""
Post-hoc analysis 5: the 5 clean agent runs that didn't submit.

All five used the 40-step budget; the harness's forced submit was then
refused because errors were left without an "unresolved" flag. For each
run: how the steps were spent (tool calls by kind, and in which step the
agent first ran the checks and first tried to submit), and which findings
blocked the forced submit. The 19 runs that submitted are the comparison.

Run: python analysis/non_submits.py  (writes analysis/out/non_submits.md)
"""

from __future__ import annotations

import re
from collections import Counter
from statistics import mean
from typing import Any

from common import md_table, runs, trace, write

KINDS = {
    "find pages": {"page_index", "search_report", "skip_page"},
    "read text": {"read_page_text"},
    "extract": {"extract_from_page"},
    "add": {"add_values"},
    "update / remove": {"update_value", "remove_value"},
    "checks": {"run_checks"},
    "list values": {"list_values"},
    "submit": {"submit"},
    "try unit spellings": {"convert_units"},
}
RULE = re.compile(r"^(R\d+) on ")


def kind(name: str) -> str:
    return next((k for k, names in KINDS.items() if name in names), "other")


def profile(run) -> dict[str, Any]:
    events = trace(run)
    calls = [e for e in events if e.type == "tool_call"]
    s = run.json("summary.json")
    steps_with = Counter()
    for step in {e.step for e in calls}:
        for k in {kind(e.name) for e in calls if e.step == step}:
            steps_with[k] += 1
    unit_updates = sum(1 for e in calls if e.name == "update_value"
                       and "unit_as_printed" in (e.args.get("changes") or {}))
    firsts = {k: min([e.step for e in calls if kind(e.name) == k] or [None], key=lambda x: x or 99)
              for k in ("checks", "submit")}
    blocked = Counter()
    forced = s.get("forced_submit_result") or {}
    for msg in (forced.get("errors") or []) if isinstance(forced, dict) else []:
        m = RULE.match(msg)
        rule = m.group(1) if m else "?"
        if rule == "R1":
            if "not recognised" in msg:
                rule = "R1 unit not recognised"
            elif "unit, expected" in msg:
                rule = "R1 unit of another kind"
            else:
                rule = "R1 other"
        blocked[rule] += 1
    return {"run": run.key, "submitted": s["submitted"], "steps": s["steps"],
            "calls": Counter(kind(e.name) for e in calls), "steps_with": steps_with,
            "unit_updates": unit_updates, "first_checks": firsts["checks"],
            "first_submit": firsts["submit"], "blocked": blocked,
            "values": s["values"], "todo": s.get("table_pages_todo")}


def main() -> None:
    profs = [profile(r) for r in runs("agent")]
    fail = [p for p in profs if not p["submitted"]]
    ok = [p for p in profs if p["submitted"]]
    kinds = list(KINDS) + ["other"]
    rows = [[p["run"].split("/", 2)[2], p["values"]] + [p["calls"][k] for k in kinds]
            + [p["unit_updates"], p["first_checks"], p["first_submit"] or "–", p["todo"]] for p in fail]
    rows.append(["mean of the 19 that submitted", f"{mean(p['values'] for p in ok):.0f}"]
                + [f"{mean(p['calls'][k] for p in ok):.1f}" for k in kinds]
                + [f"{mean(p['unit_updates'] for p in ok):.1f}",
                   f"{mean(p['first_checks'] for p in ok if p['first_checks']):.1f}",
                   f"{mean(p['first_submit'] for p in ok if p['first_submit']):.1f}", "–"])
    out = ["### Tool calls in the 40 steps\n\n" + md_table(
        ["run", "values"] + kinds + ["of the updates: unit changes", "first run_checks (step)",
                                     "first own submit (step)", "table pages left"], rows)]
    rows = [[p["run"].split("/", 2)[2]] + [p["steps_with"][k] for k in kinds] for p in fail]
    rows.append(["mean of the 19 that submitted"] + [f"{mean(p['steps_with'][k] for p in ok):.1f}"
                                                      for k in kinds])
    out.append("Steps that included each kind of call (a step can hold several calls):\n\n"
               + md_table(["run"] + kinds, rows))
    keys = sorted({k for p in fail for k in p["blocked"]})
    out.append("### Findings that blocked the forced submit\n\n" + md_table(
        ["run"] + keys + ["total"],
        [[p["run"].split("/", 2)[2]] + [p["blocked"][k] for k in keys] + [sum(p["blocked"].values())]
         for p in fail]))
    write("non_submits", "\n\n".join(out))


if __name__ == "__main__":
    main()
