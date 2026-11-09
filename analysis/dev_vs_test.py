"""
Post-hoc analysis 9: the agent on dev (at agent-freeze-v2) and on test.

Dev: the v2 confirmation runs, one clean run per dev report (34/10-7,
6407/9-1; 1/9-6 S is a gas condensate outside the scope and has no
labels), and the v2 error-injection runs on 6407/9-1 (seed 7), listed in
docs/findings.md ("Agent v2: why and what changed"). They are rescored here
with the current scorer, so both sides use the same scoring. Test: the
official final runs (micro-averaged).

To explain the gap it also measures, per split, how many labeled units the
frozen unit parser doesn't recognise (each one draws an R1 error when the
agent transcribes it as printed) and how many are bare gauge/absolute-
ambiguous pressures.

Run: python analysis/dev_vs_test.py  (writes analysis/out/dev_vs_test.md)
"""

from __future__ import annotations

import json
from collections import Counter

from common import (ROOT, added_as, gold, history, ids_of_split, md_table, pct, runs, shown_findings,
                    trace, write)

from pvt_agent.eval.perturb_eval import _gold_index, reading
from pvt_agent.schema import PVTValue

from pvt_agent.eval.score import Counts, score
from pvt_agent.schema import ExtractionRecord
from pvt_agent.validation.units import PROPERTY_KINDS, Kind, convert

DEV_CLEAN = ["agent-20261107-172009-512d", "agent-20261107-173533-f07a"]
DEV_INJECT = {"agent_recovery": "perturb-agent-20261107-175000",
              "agent_norecovery": "perturb-norecovery-20261107-180925"}


def add(a: Counts, b: Counts) -> None:
    for f in ("gold", "pred", "matched", "value_ok", "unit_ok", "page_ok", "ignored"):
        setattr(a, f, getattr(a, f) + getattr(b, f))


def clean_metrics(records: list[tuple[ExtractionRecord, dict]]) -> dict[str, str]:
    tot = Counts()
    for rec, _ in records:
        add(tot, score(rec, gold(rec.report_id)).overall)
    m = tot.metrics()
    sums = [s for _, s in records]
    return {"runs": str(len(records)), "labels per report": f"{tot.gold / len(records):.0f}",
            "value": pct(m["value_accuracy"], 1), "unit": pct(m["unit_accuracy"], 1),
            "recall": pct(m["completeness"], 1), "precision": pct(m["precision"], 1),
            "page": pct(m["provenance_accuracy"], 1),
            "submitted": f"{sum(bool(s.get('submitted')) for s in sums)} of {len(sums)}",
            "steps (mean)": f"{sum(int(s['steps']) for s in sums) / len(sums):.1f}",
            "cost / run": f"${sum(float(s['cost_usd']) for s in sums) / len(sums):.3f}"}


def inject_metrics(perturbs: list[dict]) -> dict[str, str]:
    t = Counter()
    for p in perturbs:
        for v in p["metrics"]["by_type"].values():
            for f in ("added", "detected", "scorable", "recovered"):
                t[f] += v.get(f) or 0
        ff = p["metrics"].get("false_fix") or {}
        t["ff"] += ff.get("false_fixes", 0)
        t["ca"] += ff.get("correct_at_add", 0)
        t["clean"] += p["metrics"]["clean_values_added"]
        t["named"] += p["metrics"]["clean_values_named_by_checks"]
    return {"detected": f"{t['detected']} of {t['added']} ({pct(t['detected'], t['added'])}%)",
            "recovered": f"{t['recovered']} of {t['scorable']} ({pct(t['recovered'], t['scorable'])}%)",
            "false fixes": f"{t['ff']} of {t['ca']} ({pct(t['ff'], t['ca'])}%)",
            "clean values named": f"{t['named']} of {t['clean']} ({pct(t['named'], t['clean'])}%)"}


def unrecovered(run_dirs: list) -> Counter:
    """Recoverable corruptions that were detected but not recovered, by
    whether a finding naming the value ever reached the agent (run_checks
    shows at most 40) and whether the agent touched the value."""
    out = Counter()
    for rd in run_dirs:
        class R:  # a minimal Run for trace()
            run_dir = rd
        events = trace(R)
        p = json.loads((rd / "perturb.json").read_text())
        aa = added_as(events)
        hist = history(events)
        g = gold(p["settings"]["report_id"])
        final = ExtractionRecord.load(rd / "record.json")
        from pvt_agent.eval.perturb_eval import _correct_golds
        correct = _correct_golds(final, g)
        finals = {reading(v) for v in final.values}
        shown_ids = {vid for e in events for f in shown_findings(e) for vid in f.get("values", [])}
        for c in p["corruptions"]:
            gi = _gold_index(PVTValue.model_validate(c["original"]), g)
            if gi is None or not c["detected_by"]:
                continue
            if gi in correct and reading(c["corrupted"]) not in finals:
                out["recovered"] += 1
                continue
            vid = aa.get(c["candidate"])
            later = hist[vid][1:] if vid is not None else []
            if any(h["action"] == "remove" for h in later):
                did = "agent removed it"
            elif any(reading(h["before"]) != reading(h["after"]) for h in later):
                did = "agent changed it, not to the true reading"
            elif later:
                did = "agent only flagged it"
            else:
                did = "agent left it"
            out[("shown" if vid in shown_ids else "never shown (beyond the 40)", did)] += 1
    return out


def label_units(split: str) -> dict[str, str]:
    """How the frozen parser takes the labeled units of a split."""
    n = unknown = ambiguous = none = cond = cond_bad = 0
    for rid in ids_of_split(split):
        try:
            g = gold(rid)
        except FileNotFoundError:
            continue  # 1/9-6 S has no labels
        for v in g.values:
            n += 1
            if v.pressure and v.pressure.unit:
                cond += 1
                c = convert(1.0, v.pressure.unit, Kind.PRESSURE)
                cond_bad += not c.ok
            if not v.unit_as_printed:
                none += 1
                continue
            c = convert(1.0, v.unit_as_printed, PROPERTY_KINDS[v.property])
            if c.problem == "ambiguous_gauge":
                ambiguous += 1
            elif not c.ok and c.problem not in ("missing",):
                unknown += 1
    return {"labeled values": str(n), "unit not recognised by the frozen parser": f"{pct(unknown, n)}%",
            "bare gauge/absolute-ambiguous pressure unit": f"{pct(ambiguous, n)}%",
            "no unit printed": f"{pct(none, n)}%",
            "condition pressures the frozen parser can't settle (ambiguous or unknown)":
                f"{cond_bad} of {cond} ({pct(cond_bad, cond)}%)"}


def main() -> None:
    dev = [(ExtractionRecord.load(ROOT / "runs" / r / "record.json"),
            json.loads((ROOT / "runs" / r / "summary.json").read_text())) for r in DEV_CLEAN]
    test = [(r.record(), r.json("summary.json")) for r in runs("agent")]
    d, t = clean_metrics(dev), clean_metrics(test)
    out = ["### Clean runs\n\n" + md_table(["metric", "dev (v2, 2 runs)", "test (24 runs)"],
                                           [[k, d[k], t[k]] for k in d])]
    rows = []
    for system, name in DEV_INJECT.items():
        dv = inject_metrics([json.loads((ROOT / "runs" / name / "perturb.json").read_text())])
        tv = inject_metrics([r.json("perturb.json") for r in runs(system)])
        for k in dv:
            rows.append([system.replace("agent_", "agent, "), k, dv[k], tv[k]])
    out.append("### Error injection (dev: 6407/9-1, seed 7)\n\n" + md_table(
        ["agent", "metric", "dev (v2, 1 run)", "test"], rows))
    dv = unrecovered([ROOT / "runs" / DEV_INJECT["agent_recovery"]])
    tv = unrecovered([r.run_dir for r in runs("agent_recovery")])
    keys = sorted(k for k in set(dv) | set(tv) if k != "recovered")
    out.append("### Detected corruptions, with recovery: recovered, or why not\n\n" + md_table(
        ["", "dev (1 run)", "test (16 runs)"],
        [["recovered", dv["recovered"], tv["recovered"]]] +
        [[f"not recovered: finding {a}, {b}", dv[(a, b)], tv[(a, b)]] for a, b in keys]))
    du, tu = label_units("dev"), label_units("test")
    out.append("### Labeled units, by how the frozen parser takes them\n\n" + md_table(
        ["", "dev", "test"], [[k, du[k], tu[k]] for k in du]))
    write("dev_vs_test", "\n\n".join(out))


if __name__ == "__main__":
    main()
