"""
Post-hoc analysis 1: the agent's false fixes in the error-injection runs.

A false fix (pvt_agent.eval.perturb_eval) is a value that was not
corrupted, read a label correctly (value and unit) when the agent added it,
was then updated or removed by the agent, and whose label is not correctly
matched in the final record. The official counts are 206 of 1,099 (with
recovery, 16 runs) and 13 of 565 (without, 8 runs); this script
reproduces them run by run from the traces and then asks:

  - what changed between the value as added and as submitted
    (removed, number, unit text, test type, pressure, other fields);
  - for a unit change, whether the new unit is the same unit spelled
    differently (unit_classes) or a different one;
  - which checks named the value at the last check point before the agent
    first changed it (all rules but R11 recomputed on the replayed record,
    R11 as shown to the agent), and which rules the agent's reason cites;
  - the net effect per seed: corrupted values recovered minus correct
    values broken, with genuine harm counted apart from spelling-only
    changes.

Run: python analysis/false_fixes.py  (writes analysis/out/false_fixes*.md)
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

from common import (PVTValue, gold, history, md_table, added_as, pct, replay, runs, trace,
                    flags_without_r11, shown_findings, write)
from unit_classes import SPELLING, classify

from pvt_agent.eval.perturb_eval import _correct_golds, _gold_index, reading
from pvt_agent.schema import PVTProperty
from pvt_agent.validation.units import Kind, convert

FIELDS = ["value", "unit_as_printed", "test_type", "pressure", "temperature", "property"]
FIELD_NAMES = {"value": "number", "unit_as_printed": "unit text", "test_type": "test type",
               "pressure": "pressure", "temperature": "temperature", "property": "property"}
RULE_IN_TEXT = re.compile(r"\bR(\d{1,2})\b")


def _psia(p: dict[str, Any] | None) -> float | None:
    """A condition pressure in psia, or None (no pressure, or a unit that
    doesn't convert)."""
    if not p or p.get("value") is None:
        return None
    c = convert(float(p["value"]), p.get("unit") or "", Kind.PRESSURE, assume_gauge="gauge")
    return c.value if c.ok else None


def what_changed(before: dict[str, Any], after: dict[str, Any] | None) -> list[str]:
    """The reading fields that differ, by name; ["removed"] if removed."""
    if after is None:
        return ["removed"]
    return [FIELD_NAMES[f] for f in FIELDS if before.get(f) != after.get(f)]


def spelling_only(before: dict[str, Any], after: dict[str, Any] | None) -> tuple[bool, str]:
    """Whether every change is a respelling of the same thing (unit text that
    is the same unit, or a pressure written differently that is the same
    pressure); with the unit class for unit changes."""
    if after is None:
        return False, ""
    prop = PVTProperty(before["property"])
    ok, unit_class = True, ""
    for f in FIELDS:
        if before.get(f) == after.get(f):
            continue
        if f == "unit_as_printed":
            cls, detail = classify(before.get(f), after.get(f), prop)
            unit_class = f"{cls} ({detail})" if detail else cls
            ok &= cls == SPELLING
        elif f == "pressure":
            a, b = _psia(before.get(f)), _psia(after.get(f))
            ok &= a is not None and b is not None and abs(a - b) <= 0.5
        else:
            ok = False
    return ok, unit_class


def analyse_run(run) -> dict[str, Any]:
    """False fixes of one run, each with its change, trigger and class."""
    events = trace(run)
    hist = history(events)
    p = run.json("perturb.json")
    aa = added_as(events)
    corrupted_vids = {aa[c["candidate"]] for c in p["corruptions"] if c["candidate"] in aa}
    g = gold(run.report_id)
    final = run.record()
    correct = _correct_golds(final, g)
    at_add = {vid: h[0]["after"] for vid, h in hist.items() if h[0]["action"] == "add"}
    last = {vid: (None if h[-1]["action"] == "remove" else h[-1]["after"]) for vid, h in hist.items()}
    clean = [vid for vid in at_add if vid not in corrupted_vids]
    correct_at_add = [(vid, gi) for vid in clean
                      if (gi := _gold_index(PVTValue.model_validate(at_add[vid]), g)) is not None]
    fixes = [vid for vid, gi in correct_at_add
             if (last[vid] is None or reading(last[vid]) != reading(at_add[vid])) and gi not in correct]
    official = p["metrics"]["false_fix"]
    assert sorted(fixes) == sorted(official["values"]), run.key  # same definition, same values
    assert len(correct_at_add) == official["correct_at_add"], run.key

    # Flags at every check point, to find what named a value before its first change.
    snaps = []
    for snap in replay(events):
        named = flags_without_r11(snap.record(run.report_id))
        flags = defaultdict(set)
        for i, rules in named.items():
            flags[snap.ids[i]] |= set(rules)
        for f in shown_findings(snap.event):
            if f.get("rule") == "R11":
                for vid in f.get("values", []):
                    flags[vid].add("R11")
        snaps.append((snap.event.t, flags))

    rows = []
    for vid in fixes:
        changes = [h for h in hist[vid] if h["action"] != "add" and reading(h["after"] or {})
                   != reading(h["before"] or {}) or h["action"] == "remove"]
        first = changes[0]
        before_checks = [f for t, f in snaps if t < first["at"]]
        trigger = sorted(before_checks[-1].get(vid, set())) if before_checks else []
        cited = sorted({f"R{n}" for c in changes for n in RULE_IN_TEXT.findall(c["reason"] or "")},
                       key=lambda r: int(r[1:]))
        spell, unit_class = spelling_only(at_add[vid], last[vid])
        rows.append({"run": run.key, "seed": run.seed, "vid": vid,
                     "property": at_add[vid]["property"],
                     "changed": what_changed(at_add[vid], last[vid]),
                     "unit_class": unit_class, "spelling_only": spell,
                     "trigger": trigger, "cited": cited,
                     "before": at_add[vid], "after": last[vid],
                     "reasons": [c["reason"] for c in changes]})
    dup = Counter(gi for _, gi in correct_at_add)
    return {"fixes": rows, "correct_at_add": len(correct_at_add),
            "correct_at_add_shared_label": sum(n for n in dup.values() if n > 1),
            "clean_added": len(clean), "corrupted_added": len(corrupted_vids),
            "recovered": sum(t.get("recovered", 0) for t in p["metrics"]["by_type"].values()),
            "scorable": sum(t.get("scorable", 0) for t in p["metrics"]["by_type"].values())}


def main() -> None:
    results = {s: [(r, analyse_run(r)) for r in runs(s)] for s in ("agent_recovery", "agent_norecovery")}
    names = {"agent_recovery": "with recovery", "agent_norecovery": "no recovery"}
    out = []

    # Denominators
    rows = []
    for s, rr in results.items():
        rows.append([names[s], len(rr), sum(a["clean_added"] for _, a in rr),
                     sum(a["correct_at_add"] for _, a in rr),
                     sum(a["correct_at_add_shared_label"] for _, a in rr),
                     sum(len(a["fixes"]) for _, a in rr)])
    out.append("### Denominators\n\n" + md_table(
        ["agent", "runs", "uncorrupted values added", "of them correct when added",
         "of those, reading a label another value also reads", "false fixes"], rows))

    # What changed
    fixes = {s: [f for _, a in rr for f in a["fixes"]] for s, rr in results.items()}
    combos = {s: Counter(" + ".join(f["changed"]) for f in fx) for s, fx in fixes.items()}
    keys = sorted(set(combos["agent_recovery"]) | set(combos["agent_norecovery"]),
                  key=lambda k: -combos["agent_recovery"][k])
    out.append("### What changed (value as added -> as submitted)\n\n" + md_table(
        ["change", "with recovery", "no recovery"],
        [[k, combos["agent_recovery"][k], combos["agent_norecovery"][k]] for k in keys]))

    # Unit changes
    units = Counter((f["unit_class"].split(" (")[0], f["unit_class"]) for f in fixes["agent_recovery"]
                    if "unit text" in f["changed"])
    examples = defaultdict(Counter)
    for f in fixes["agent_recovery"]:
        if "unit text" in f["changed"]:
            examples[f["unit_class"]][f"{f['before'].get('unit_as_printed')} -> "
                                      f"{(f['after'] or {}).get('unit_as_printed')}"] += 1
    out.append("### Unit changes among the false fixes (with recovery)\n\n" + md_table(
        ["class", "false fixes", "examples (old -> new, count)"],
        [[full, n, "; ".join(f"`{e}` ({c})" for e, c in examples[full].most_common(4))]
         for (_, full), n in units.most_common()]))

    # Triggers
    def trig(f: dict[str, Any]) -> str:
        return "+".join(f["trigger"]) if f["trigger"] else "no check named it"
    trig_c = {s: Counter(trig(f) for f in fx) for s, fx in fixes.items()}
    rules_any = {s: Counter(r for f in fx for r in (f["trigger"] or ["none"])) for s, fx in fixes.items()}
    cited = {s: Counter(r for f in fx for r in (f["cited"] or ["none cited"])) for s, fx in fixes.items()}
    keys = sorted(set(trig_c["agent_recovery"]) | set(trig_c["agent_norecovery"]),
                  key=lambda k: -trig_c["agent_recovery"][k])
    out.append("### Checks naming the value before its first change\n\n" + md_table(
        ["checks (last check point before the change)", "with recovery", "no recovery"],
        [[k, trig_c["agent_recovery"][k], trig_c["agent_norecovery"][k]] for k in keys]))
    rk = sorted(set(rules_any["agent_recovery"]) | set(cited["agent_recovery"]),
                key=lambda r: (not r.startswith("R"), int(r[1:]) if r[1:].isdigit() else 99))
    out.append("Per rule (a value named by two rules counts for both), with the rules the "
               "agent's own reason cites:\n\n" + md_table(
                   ["rule", "named the value (with recovery)", "cited in the reason (with recovery)"],
                   [[r, rules_any["agent_recovery"][r], cited["agent_recovery"][r]] for r in rk]))

    # Change x trigger (with recovery)
    cross = Counter((" + ".join(f["changed"]), trig(f)) for f in fixes["agent_recovery"])
    out.append("### Change by trigger (with recovery, top 15)\n\n" + md_table(
        ["change", "checks", "false fixes"], [[a, b, n] for (a, b), n in cross.most_common(15)]))

    # Net effect per seed
    rows = []
    for s, rr in results.items():
        for seed in sorted({r.seed for r, _ in rr}):
            sel = [a for r, a in rr if r.seed == seed]
            rec = sum(a["recovered"] for a in sel)
            fx = [f for a in sel for f in a["fixes"]]
            spell = sum(f["spelling_only"] for f in fx)
            genuine = len(fx) - spell
            rows.append([names[s], seed, len(sel), sum(a["scorable"] for a in sel), rec, genuine, spell,
                         rec - genuine, rec - len(fx)])
    out.append("### Net effect per seed\n\n" + md_table(
        ["agent", "seed", "runs", "recoverable corruptions", "recovered", "correct values broken (genuine)",
         "spelling-only changes", "net (recovered - genuine)", "net (recovered - all false fixes)"], rows))

    # Per property (with recovery)
    prop = Counter((f["property"], f["spelling_only"]) for f in fixes["agent_recovery"])
    props = sorted({p for p, _ in prop}, key=lambda p: -(prop[(p, True)] + prop[(p, False)]))
    out.append("### By property (with recovery)\n\n" + md_table(
        ["property", "genuine", "spelling only"], [[p, prop[(p, False)], prop[(p, True)]] for p in props]))

    # Examples: every genuine one (both agents), then a few spelling-only ones
    def row(f: dict[str, Any]) -> list[Any]:
        b, a = f["before"], f["after"]
        def show(v: dict[str, Any]) -> str:
            return (f"{v['property']} {v['value']} [{v.get('unit_as_printed')}] {v['test_type']}"
                    f" p={(v.get('pressure') or {}).get('value')}")
        return [names[f["run"].split("/")[1]],
                f["run"].split("/", 2)[2], "spelling only" if f["spelling_only"] else "genuine",
                show(b), "removed" if a is None else show(a), "+".join(f["trigger"]) or "–",
                (f["reasons"][0] or "")[:100]]
    genuine = [f for fx in fixes.values() for f in fx if not f["spelling_only"]]
    spelling = [f for f in fixes["agent_recovery"] if f["spelling_only"]]
    picks = genuine + [next(f for f in spelling if f["unit_class"].startswith(SPELLING) and k in f["unit_class"])
                       for k in ("typography", "basis words")]
    out.append("### Every genuine false fix, and two spelling-only examples\n\n" + md_table(
        ["agent", "run", "kind", "as added", "as submitted", "checks", "agent's reason (first change)"],
        [row(f) for f in picks]))
    write("false_fixes", "\n\n".join(out))


if __name__ == "__main__":
    main()
