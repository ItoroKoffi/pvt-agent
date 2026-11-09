"""
Post-hoc analysis 4: unit mismatches in the clean runs.

Every pair the frozen scorer matched but marked unit-wrong (unit_ok False)
is classified (unit_classes.classify) as
  a. the same unit spelled differently (typography, or basis words dropped),
  b. convertible but a different unit (psig vs psia, scf/bbl vs m3/m3),
  c. a wrong unit,
  d. missing (the label has a unit, the prediction none),
  e. unit text where the label has none (a column symbol such as V/Vsat),
  f. the label's "unit" is a phrase the parser can't read (e.g. a basis).
For the agent, each mismatched value is followed back through the trace:
was its unit changed by update_value, and had R1 named the value at the
check point before that change? Units are stored as printed, so a unit the
agent rewrote is a mismatch even when it means the same thing.

Run: python analysis/unit_errors.py  (writes analysis/out/unit_errors.md)
"""

from __future__ import annotations

from collections import Counter, defaultdict

from common import flags_without_r11, gold, history, md_table, pct, replay, runs, trace, write
from unit_classes import CLASSES, classify

from pvt_agent.eval.score import score

SYSTEMS = {"agent": "Agent (v2)", "rag": "Conventional RAG", "direct": "Direct LLM"}


def agent_unit_origin(run) -> dict[int, str]:
    """Final value index -> how its unit came to be: as extracted, changed
    after an R1 finding, or changed without one."""
    events = trace(run)
    snaps = list(replay(events))
    hist = history(events)
    flags_at = []
    for snap in snaps:
        f = flags_without_r11(snap.record(run.report_id))
        flags_at.append((snap.event.t, {snap.ids[i]: set(r) for i, r in f.items()}))
    final_ids = snaps[-1].ids
    out = {}
    for i, vid in enumerate(final_ids):
        unit_changes = [h for h in hist[vid] if h["action"] == "update"
                        and (h["before"] or {}).get("unit_as_printed") != (h["after"] or {}).get("unit_as_printed")]
        if not unit_changes:
            out[i] = "unit as extracted"
            continue
        first = unit_changes[0]
        before = [f for t, f in flags_at if t < first["at"]]
        named = before[-1].get(vid, set()) if before else set()
        out[i] = "unit changed after an R1 finding" if "R1" in named else "unit changed, R1 hadn't named it"
    return out


def main() -> None:
    out = []
    counts = {s: Counter() for s in SYSTEMS}
    details = {s: Counter() for s in SYSTEMS}
    pairs_total = Counter()
    origin = Counter()
    origin_class = Counter()
    for system in SYSTEMS:
        for run in runs(system):
            g, rec = gold(run.report_id), run.record()
            sc = score(rec, g)
            org = agent_unit_origin(run) if system == "agent" else {}
            assert not org or len(org) == len(rec.values), run.key
            for pr in sc.pairs:
                pairs_total[system] += 1
                if pr.unit_ok:
                    continue
                gv, pv = g.values[pr.gold], rec.values[pr.pred]
                cls, detail = classify(gv.unit_as_printed, pv.unit_as_printed, gv.property)
                counts[system][cls] += 1
                details[system][(cls, detail, gv.unit_as_printed, pv.unit_as_printed)] += 1
                if system == "agent":
                    origin[org[pr.pred]] += 1
                    origin_class[(org[pr.pred], cls)] += 1
    rows = []
    for cls in CLASSES:
        rows.append([cls] + [f"{counts[s][cls]} ({pct(counts[s][cls], sum(counts[s].values()))}%)"
                             for s in SYSTEMS])
    rows.append(["all unit mismatches"] + [sum(counts[s].values()) for s in SYSTEMS])
    rows.append(["matched pairs"] + [pairs_total[s] for s in SYSTEMS])
    rows.append(["unit accuracy if a. and e. counted as right"] + [
        pct(pairs_total[s] - sum(counts[s].values()) + counts[s][CLASSES[0]] + counts[s][CLASSES[4]],
            pairs_total[s]) for s in SYSTEMS])
    rows.append(["official unit accuracy"] + [pct(pairs_total[s] - sum(counts[s].values()), pairs_total[s])
                                              for s in SYSTEMS])
    out.append("### Unit mismatches in the clean runs (all 24 runs per system)\n\n" + md_table(
        ["class"] + list(SYSTEMS.values()), rows))
    out.append("### Agent: where its mismatched units came from\n\n" + md_table(
        ["origin", "mismatches"] + [c.split(".")[0] for c in CLASSES],
        [[o, n] + [origin_class[(o, c)] for c in CLASSES] for o, n in origin.most_common()]))
    for s, title in SYSTEMS.items():
        top = details[s].most_common(10)
        out.append(f"Most frequent, {title}:\n\n" + md_table(
            ["class", "detail", "label unit", "predicted unit", "pairs"],
            [[c.split(".")[0], d, f"`{gu}`", f"`{pu}`", n] for (c, d, gu, pu), n in top]))
    write("unit_errors", "\n\n".join(out))


if __name__ == "__main__":
    main()
