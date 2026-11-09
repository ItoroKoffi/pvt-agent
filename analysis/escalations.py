"""
Post-hoc analysis 7: findings that suggest asking the user, and what the
agent did instead.

Only one finding suggests ask_user: R9's warning on two conflicting values
for the same quantity at the same conditions, when nothing in test type or
basis explains the difference. In eval mode the prompt tells the agent
that ask_user is unavailable and to record ambiguities in flags
(agent/prompts.py), so the official ask_user count is 0 in every run.

For each conflicting pair (two value ids) in every agent run, from the
first check point that found it:
  - was it shown to the agent (run_checks shows at most 40 findings),
  - what the agent did to the two values afterwards: removed one, changed
    a reading field, only added flags, or nothing,
  - whether the conflict was still there at the last check point.

Run: python analysis/escalations.py  (writes analysis/out/escalations.md)
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from common import AGENT_SYSTEMS, history, md_table, replay, runs, shown_findings, trace, write

from pvt_agent.eval.perturb_eval import reading
from pvt_agent.validation.rules import Action, run_checks


def conflicts(run) -> list[dict[str, Any]]:
    events = trace(run)
    hist = history(events)
    first_seen: dict[tuple[str, str], dict[str, Any]] = {}
    last_pairs: set[tuple[str, str]] = set()
    snaps = list(replay(events))
    for snap in snaps:
        pairs = set()
        for r in run_checks(snap.record(run.report_id)).results:
            if r.suggested_action is Action.ASK_USER:
                pair = tuple(sorted(snap.ids[i] for i in r.values))
                pairs.add(pair)
                if pair not in first_seen:
                    first_seen[pair] = {"t": snap.event.t, "message": r.message,
                                        "property": snap.values[pair[0]]["property"], "shown": False}
        for f in shown_findings(snap.event):
            if f.get("action") == "ask_user":
                pair = tuple(sorted(f["values"]))
                if pair in first_seen:
                    first_seen[pair]["shown"] = True
        last_pairs = pairs
    out = []
    for pair, info in first_seen.items():
        done = Counter()
        for vid in pair:
            for h in hist[vid]:
                if h["at"] <= info["t"]:
                    continue
                if h["action"] == "remove":
                    done["removed one"] += 1
                elif reading(h["before"]) != reading(h["after"]):
                    done["changed a reading field"] += 1
                elif (h["before"] or {}).get("flags") != (h["after"] or {}).get("flags"):
                    flags = " ".join((h["after"] or {}).get("flags") or [])
                    done["added an 'unresolved' flag" if "unresolved" in flags else "added another flag"] += 1
        action = ("removed one" if done["removed one"] else
                  "changed a reading field" if done["changed a reading field"] else
                  "added an 'unresolved' flag" if done["added an 'unresolved' flag"] else
                  "added another flag" if done["added another flag"] else "nothing")
        out.append({"run": run.key, "pair": pair, "property": info["property"], "shown": info["shown"],
                    "action": action, "open_at_end": pair in last_pairs, "message": info["message"]})
    return out


def main() -> None:
    rows = [c for system in AGENT_SYSTEMS for run in runs(system) for c in conflicts(run)]
    escalations = sum(len(run.json("summary.json").get("escalations") or [])
                      for run in runs("agent")) if runs("agent") else 0
    out = [f"{len(rows)} conflicting pairs that suggested ask_user, in "
           f"{len({r['run'] for r in rows})} of {sum(1 for s in AGENT_SYSTEMS for _ in runs(s))} agent "
           f"runs; ask_user calls in the clean runs: {escalations}."]
    t = Counter((r["shown"], r["action"], r["open_at_end"]) for r in rows)
    out.append("### What the agent did\n\n" + md_table(
        ["shown to the agent", "what it did", "conflict still there at the end", "pairs"],
        [["yes" if s else "no (beyond the 40 shown)", a, "yes" if o else "no", n]
         for (s, a, o), n in sorted(t.items(), key=lambda kv: -kv[1])]))
    out.append("By property:\n\n" + md_table(
        ["property", "pairs"], [[p, n] for p, n in Counter(r["property"] for r in rows).most_common()]))
    ex = [r for r in rows if r["shown"]][:8]
    out.append("Examples (shown to the agent):\n\n" + md_table(
        ["run", "what it did", "still there", "finding"],
        [[r["run"].split("/", 1)[1], r["action"], "yes" if r["open_at_end"] else "no", r["message"][:150]]
         for r in ex]))
    write("escalations", "\n\n".join(out))


if __name__ == "__main__":
    main()
