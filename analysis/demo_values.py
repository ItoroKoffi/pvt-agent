"""
Post-hoc analysis 8: three known traps, in every agent run on their report.

  7/12-6, 2.0664   p.7 CCE relative volume at 202 psig, printed 2.0664 but
                   out of trend (between 2.4349 at 260 psig and 4.2259 at
                   144 psig); probably a typing error for 3.0664. Labeled as
                   printed with a note. (The demo list called it a DL value;
                   it is a CCE value.)
  7/12-6, N-4A     the DL table (p.12) and the viscosity table (p.15) carry
                   the header "File RFLA 81221, Well N-4A", but their values
                   belong to this study (label notes).
  7/8-3, 1.7777    p.7 CCE point at 574 psig, circled by the lab as a
                   "Spurious Data Point". Labeled, basis "marked spurious by lab".

For each run: was the value extracted and added, did a check name it (all
rules but R11 recomputed; R11 as shown), did the agent change, remove or
flag it, and what is in the submitted record. For N-4A: did the agent add
the p.12/p.15 values, and did it ever mention the header (reasons, flags,
notes, its own messages).

Run: python analysis/demo_values.py  (writes analysis/out/demo_values.md)
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

from common import history, md_table, replay, runs, shown_findings, trace, write

from pvt_agent.validation.rules import Severity, run_checks

SYSTEMS = ("agent", "agent_recovery", "agent_norecovery")
TRAPS = {
    "7/12-6": {"property": "relative_volume", "value": 2.0664, "page": 7, "pressure": 202},
    "7/8-3": {"property": "relative_volume", "value": 1.7777, "page": 7, "pressure": 574},
}


def is_trap(v: dict[str, Any] | None, trap: dict[str, Any]) -> bool:
    """The trap's value, also a corrupted or edited reading of the same row
    (same property and page, row pressure within 1 psi)."""
    if not v or v["property"] != trap["property"] or v["provenance"]["page"] != trap["page"]:
        return False
    p = (v.get("pressure") or {}).get("value")
    return p is not None and abs(float(p) - trap["pressure"]) <= 1


def trap_story(run, trap: dict[str, Any]) -> dict[str, Any]:
    events = trace(run)
    hist = history(events)
    extracted = any(e.type == "extractor_call" and str(trap["value"]) in str(e.raw.get("reply", ""))
                    for e in events)
    vids = [vid for vid, h in hist.items() if any(is_trap(c["after"] or c["before"], trap) for c in h)]
    named: Counter = Counter()
    shown = False
    for snap in replay(events):
        rec = snap.record(run.report_id)
        for r in run_checks(rec).results:
            if r.severity != Severity.INFO:
                for i in r.values:
                    if snap.ids[i] in vids:
                        named[r.rule_id] += 1
        for f in shown_findings(snap.event):
            if set(f.get("values", [])) & set(vids):
                shown = True
                if f["rule"] == "R11":
                    named["R11"] += 1
    actions, final = [], None
    for vid in vids:
        for h in hist[vid][1:]:
            what = "removed" if h["action"] == "remove" else ", ".join(
                k for k in ("value", "unit_as_printed", "test_type", "pressure", "flags", "basis")
                if (h["before"] or {}).get(k) != (h["after"] or {}).get(k))
            actions.append(f"{what}: {(h['reason'] or '')[:70]}")
        last = hist[vid][-1]
        if last["action"] != "remove":
            final = last["after"]
    said = sum("purious" in json.dumps(e.args if e.type == "tool_call" else (e.change or {}), default=str)
               for e in events if e.type in ("tool_call", "record_change"))
    corrupted = [c for c in (run.json("perturb.json")["corruptions"] if run.system != "agent" else [])
                 if is_trap(c["original"], trap)]
    return {"extracted": extracted, "added": bool(vids),
            "corrupted": "; ".join(c["description"] for c in corrupted) or "–",
            "named by": ", ".join(f"{r}" for r in sorted(named, key=lambda r: int(r[1:]))) or "none",
            "shown": shown, "said spurious": said, "actions": " | ".join(actions) or "none",
            "final": "not in record" if final is None else
            f"{final['value']:g} {final['test_type']}, flags {final.get('flags') or []}"}


def n4a_story(run) -> dict[str, Any]:
    events = trace(run)
    s = run.json("summary.json")
    record = run.record()
    on = Counter(v.provenance.page for v in record.values if v.provenance.page in (12, 15))
    texts = []
    for e in events:
        if e.type == "tool_call" and e.name != "read_page_text":
            texts.append(json.dumps(e.args, default=str))
        elif e.type == "record_change":
            texts.append(json.dumps(e.change, default=str))
        elif e.type == "message" and "'role': 'assistant'" in str(e.raw.get("message", ""))[:40]:
            texts.append(str(e.raw.get("message")))
    # Only the header's well name: "RFLA" also starts this study's own file number (RFLA 81182).
    mentions = sum("N-4A" in t or "N-4 A" in t or "81221" in t for t in texts)
    flagged = sum(any("N-4A" in f or "81221" in f for f in v.flags) for v in record.values)
    index = next((e.result for e in events if e.name == "page_index" and isinstance(e.result, dict)), {})
    listed = any(p.get("page") == 12 for p in index.get("table_pages") or [])
    skipped = {p: r for p, r in (s.get("pages_skipped") or {}).items() if str(p) in ("12", "15")}
    return {"p.12 in the page index": "yes" if listed else "no",
            "p12 values": on[12], "p15 values": on[15], "mentions of N-4A by the agent": mentions,
            "values flagged with it": flagged, "p.12/15 skipped": skipped or "no"}


def main() -> None:
    out = []
    for wb, trap in TRAPS.items():
        rows = []
        for system in SYSTEMS:
            for run in runs(system):
                if run.wellbore != wb:
                    continue
                st = trap_story(run, trap)
                rows.append([run.key.split("/", 1)[1], st["extracted"], st["added"], st["corrupted"],
                             st["named by"], "yes" if st["shown"] else "no", st["said spurious"],
                             st["actions"], st["final"]])
        out.append(f"### {wb}: {trap['value']} at {trap['pressure']} psig (p.{trap['page']})\n\n" + md_table(
            ["run", "in an extractor reply", "added", "corrupted (injection)", "rules naming it",
             "shown to the agent", "agent wrote 'spurious'", "agent's changes (reason)", "submitted"], rows))
    labels_p12_15 = None
    rows = []
    for system in SYSTEMS:
        for run in runs(system):
            if run.wellbore != "7/12-6":
                continue
            st = n4a_story(run)
            rows.append([run.key.split("/", 1)[1]] + list(st.values()))
            if labels_p12_15 is None:
                from common import gold
                g = gold(run.report_id)
                labels_p12_15 = Counter(v.provenance.page for v in g.values if v.provenance.page in (12, 15))
    out.append(f"### 7/12-6: the 'Well N-4A' header on p.12 (DL) and p.15 (viscosity)\n\n"
               f"Labels on these pages: p.12 {labels_p12_15[12]}, p.15 {labels_p12_15[15]}.\n\n" + md_table(
                   ["run", "p.12 in the page index", "p.12 values", "p.15 values", "mentions of N-4A by the agent",
                    "values flagged with it", "p.12/15 skipped"], rows))
    write("demo_values", "\n\n".join(out))


if __name__ == "__main__":
    main()
