"""
Post-hoc analysis 2: how can the agent without recovery "recover" a
corrupted value?

In the ablation (perturb_eval --no-recovery) the agent can't reread a page
it has read, and a value some check named can only get flags. Yet on the
test set 12 of 55 recoverable corruptions ended correct (21.8%; 0 of 6 on
dev). For every recovered corruption this script follows the corrupted
candidate and the value that matches its label at the end:

  never added       the agent didn't add the corrupted candidate, and the
                    label is matched by another value (which page, which
                    reading)
  changed back      the agent added it and later changed it to the true
                    reading itself (allowed while no check had named it)
  removed           the agent removed it and another value matches the label
  still in record   the corrupted reading is gone but its value id is not
                    the matching one (any other case)

It also counts the same paths in the runs with recovery, and lists the dev
ablation runs found in runs/ for the 0% comparison.

Run: python analysis/no_recovery_paths.py  (writes analysis/out/no_recovery_paths.md)
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from common import (ROOT, Event, PVTValue, added_as, gold, history, ids_of_split, md_table,
                    replay, runs, trace, write)

from pvt_agent.eval.perturb_eval import _gold_index, reading
from pvt_agent.eval.score import score
from pvt_agent.schema import ExtractionRecord

CAND = re.compile(r"^(c\d+) ")


def extractions(events: list[Event]) -> dict[str, dict[str, Any]]:
    """Candidate id -> the extract_from_page call that produced it: page,
    whether it was the page's first successful reading, the focus."""
    out: dict[str, dict[str, Any]] = {}
    read: set[int] = set()
    for e in events:
        if e.name != "extract_from_page" or not isinstance(e.result, dict) or "error" in e.result:
            continue
        page = int(e.args.get("page", e.result.get("page", 0)))
        first = page not in read
        read.add(page)
        for c in e.result.get("candidates", []):
            m = CAND.match(c)
            if m:
                out[m.group(1)] = {"page": page, "first": first, "focus": e.args.get("focus")}
    return out


def paths(run) -> list[dict[str, Any]]:
    """One row per recoverable corruption of the run, with its path."""
    events = trace(run)
    p = run.json("perturb.json")
    aa = added_as(events)
    cand_of = {v: c for c, v in aa.items()}
    ext = extractions(events)
    hist = history(events)
    g = gold(run.report_id)
    final = run.record()
    sc = score(final, g)
    snaps = list(replay(events))
    final_ids = snaps[-1].ids if snaps else []
    assert len(final_ids) == len(final.values), run.key
    matcher = {pr.gold: pr for pr in sc.pairs}
    first_check = min([e.step for e in events if e.name == "run_checks" and e.step is not None]
                      or [10**6])
    final_readings = {reading(v) for v in final.values}
    rows = []
    for c in p["corruptions"]:
        gi = _gold_index(PVTValue.model_validate(c["original"]), g)
        if gi is None:
            continue  # not scorable
        pair = matcher.get(gi)
        correct = pair is not None and pair.value_ok and pair.unit_ok
        recovered = correct and reading(c["corrupted"]) not in final_readings
        vid = aa.get(c["candidate"])
        row = {"run": run.key, "type": c["type"], "page": c["page"], "recovered": recovered,
               "added": vid is not None, "path": None, "via": None}
        if not recovered:
            rows.append(row)
            continue
        match_vid = final_ids[pair.pred]
        if vid is None:
            row["path"] = "never added"
        elif match_vid == vid:
            row["path"] = "changed back by the agent"
            changes = [h for h in hist[vid] if h["action"] == "update"]
            row["via"] = "; ".join((h["reason"] or "")[:80] for h in changes)
            row["before_checks"] = min(h["step"] for h in changes) < first_check
        elif vid not in final_ids:
            row["path"] = "removed"
        else:
            row["path"] = "corrupted value changed, another value matches"
        if row["path"] != "changed back by the agent":
            mc = cand_of.get(match_vid)
            src = ext.get(mc or "", {})
            same_page = src.get("page") == c["page"]
            if not src:
                row["via"] = "matching value not from an extraction"
            elif same_page and not src["first"]:
                row["via"] = "same page, a later reading (not corrupted)"
            elif same_page:
                row["via"] = "same page, same first reading (a second candidate of the value)"
            else:
                row["via"] = f"another page (p.{src['page']}) prints the same value"
        rows.append(row)
    return rows


def dev_ablation_runs() -> list[dict[str, Any]]:
    """Dev ablation runs in runs/ (development, not official), with their
    recoverable and recovered counts."""
    dev = set(ids_of_split("dev"))
    out = []
    for f in sorted((ROOT / "runs").glob("perturb-norecovery-*/perturb.json")):
        d = json.loads(f.read_text())
        if d["settings"]["report_id"] not in dev:
            continue
        bt = d["metrics"]["by_type"].values()
        out.append({"run": f.parent.name, "report": d["settings"]["report_id"],
                    "seed": d["settings"]["seed"],
                    "scorable": sum(t.get("scorable", 0) for t in bt),
                    "recovered": sum(t.get("recovered", 0) for t in bt)})
    return out


def main() -> None:
    out = []
    for system, title in (("agent_norecovery", "No recovery"), ("agent_recovery", "With recovery")):
        rows = [r for run in runs(system) for r in paths(run)]
        rec = [r for r in rows if r["recovered"]]
        out.append(f"### {title}: {len(rec)} of {len(rows)} recoverable corruptions recovered\n\n" +
                   md_table(["path", "via", "corruptions"],
                            [[p, v, n] for (p, v), n in Counter((r["path"], r["via"] if r["path"] != "changed back by the agent" else "update_value")
                                                               for r in rec).most_common()]))
        if system == "agent_norecovery":
            out.append(md_table(["run", "type", "page", "path", "before the first run_checks", "via"],
                                [[r["run"].split("/", 2)[2], r["type"], r["page"], r["path"],
                                  {True: "yes", False: "no"}.get(r.get("before_checks"), "–"), r["via"]]
                                 for r in rec]))
            out.append("Not recovered, by whether the corrupted candidate was added:\n\n" + md_table(
                ["added", "corruptions"],
                [[a, n] for a, n in Counter(r["added"] for r in rows if not r["recovered"]).items()]))
    dev = dev_ablation_runs()
    out.append("### Dev ablation runs (development, runs/)\n\n" + md_table(
        ["run", "report", "seed", "recoverable", "recovered"],
        [[d["run"], d["report"], d["seed"], d["scorable"], d["recovered"]] for d in dev]))
    write("no_recovery_paths", "\n\n".join(out))


if __name__ == "__main__":
    main()
