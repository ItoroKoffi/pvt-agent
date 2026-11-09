"""
Post-hoc analysis 3: checks that name values which were NOT corrupted
("clean values named by a check", 36-52% by system in the official
injection summary).

For the agents the flags of every check point are recomputed on the
replayed record (all rules but R11), and a value counts as named if any
check point named it, as perturb_eval does. For the baselines the rules run
once on the corrupted record (runs/<run>/record.json). R11 needs the page
OCR, which this analysis doesn't open: the official count (with R11) minus
the recomputed count (without) is exactly the number of values that only
R11 named, because every other rule is recomputed in full (the replay
reproduces all 2,987 non-R11 findings the agent was shown).

R1 findings are split by what the unit text is:
  - a spelling the frozen parser doesn't know (unit_classes recognises it),
  - a phrase or symbol that is not a unit (basis words, "V/Vsat."),
  - no unit printed / a bare ambiguous unit (psi, BAR),
  - a real unit of the wrong kind for the property.

Run: python analysis/false_alarms.py  (writes analysis/out/false_alarms.md)
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

from common import added_as, md_table, pct, replay, runs, trace, write

from pvt_agent.schema import ExtractionRecord, PVTProperty
from pvt_agent.validation.units import PROPERTY_KINDS, Kind
from pvt_agent.validation.rules import Severity, run_checks
from unit_classes import parse_kinds

SYSTEMS = {"agent_recovery": "Agent, with recovery", "agent_norecovery": "Agent, no recovery",
           "rag_rules": "RAG record + rules", "direct_rules": "Direct record + rules"}


def named(record: ExtractionRecord) -> dict[int, list[tuple[str, str]]]:
    """Value index -> (rule, message) of the warnings/errors naming it, no R11."""
    out: dict[int, list[tuple[str, str]]] = defaultdict(list)
    for r in run_checks(record).results:
        if r.severity != Severity.INFO:
            for i in r.values:
                out[i].append((r.rule_id, r.message))
    return out


R1_FIELD = re.compile(r"^(value|pressure condition|temperature condition): ")
R1_RAW = re.compile(r"unit '(.*)' not recognised")


def r1_kind(value: dict[str, Any], message: str) -> tuple[str, str | None]:
    """(what an R1 finding on a clean value is about, the unit text), from
    the finding's message (rules.r1_units: value / pressure condition /
    temperature condition, or the gauge mix-up check)."""
    if "differ by one atmosphere" in message:
        return "gauge/absolute mix-up between bubble points", None
    m = R1_FIELD.match(message)
    where = m.group(1) if m else "value"
    if where == "value":
        unit, kinds = value.get("unit_as_printed"), PROPERTY_KINDS[PVTProperty(value["property"])]
    elif where == "pressure condition":
        unit, kinds = (value.get("pressure") or {}).get("unit"), (Kind.PRESSURE,)
    else:
        unit, kinds = (value.get("temperature") or {}).get("unit"), (Kind.TEMPERATURE,)
    if "does not say gauge or absolute" in message:
        return f"{where}: bare pressure unit (gauge or absolute?)", unit
    if "no unit printed" in message:
        return f"{where}: no unit printed", unit
    if "unit, expected" in message:
        return f"{where}: a unit of another kind", unit
    raw = R1_RAW.search(message)
    unit = raw.group(1) if raw else unit
    if parse_kinds(unit, kinds).unit is not None:
        return f"{where}: a spelling the frozen parser doesn't know", unit
    return f"{where}: not a unit (phrase, symbol, multiplier)", unit


def agent_values(run) -> tuple[list[dict[str, Any]], int]:
    """Clean (uncorrupted) values of an agent run, each with every rule that
    named it at some check point, and the unit text when R1 first did."""
    events = trace(run)
    p = run.json("perturb.json")
    aa = added_as(events)
    corrupted = {aa[c["candidate"]] for c in p["corruptions"] if c["candidate"] in aa}
    seen: dict[str, dict[str, Any]] = {}
    for snap in replay(events):
        rec = snap.record(run.report_id)
        for i, hits in named(rec).items():
            vid = snap.ids[i]
            if vid in corrupted:
                continue
            row = seen.setdefault(vid, {"rules": set(), "r1": None})
            for rule, msg in hits:
                row["rules"].add(rule)
                if rule == "R1" and row["r1"] is None:
                    row["r1"], row["unit"] = r1_kind(snap.values[vid], msg)
    clean = p["metrics"]["clean_values_added"]
    assert clean == len([v for v in {h for h in aa.values()} if v not in corrupted]), run.key
    return list(seen.values()), clean


def baseline_values(run) -> tuple[list[dict[str, Any]], int]:
    p = run.json("perturb.json")
    rec = run.record()  # the corrupted record
    corrupted = {int(c["candidate"]) for c in p["corruptions"]}
    rows = []
    for i, hits in named(rec).items():
        if i in corrupted:
            continue
        row = {"rules": {r for r, _ in hits}, "r1": None}
        for rule, msg in hits:
            if rule == "R1" and row["r1"] is None:
                row["r1"], row["unit"] = r1_kind(rec.values[i].model_dump(mode="json"), msg)
        rows.append(row)
    return rows, p["metrics"]["clean_values_added"]


def main() -> None:
    out = []
    summary, per_rule, only_rule, r1_kinds, r1_units = [], {}, {}, {}, {}
    for system, title in SYSTEMS.items():
        rows, clean, official = [], 0, 0
        for run in runs(system):
            vals, n = (agent_values if system.startswith("agent") else baseline_values)(run)
            rows += vals
            clean += n
            official += run.json("perturb.json")["metrics"]["clean_values_named_by_checks"]
        r11_only = official - len(rows)
        assert r11_only >= 0, system
        summary.append([title, clean, official, pct(official, clean), len(rows), pct(len(rows), clean),
                        r11_only, pct(r11_only, clean)])
        per_rule[title] = Counter(r for v in rows for r in v["rules"])
        only_rule[title] = Counter(next(iter(v["rules"])) for v in rows if len(v["rules"]) == 1)
        r1_kinds[title] = Counter(v["r1"] for v in rows if v["r1"])
        r1_units[title] = Counter((v["r1"], v.get("unit")) for v in rows if v["r1"])
        r1_kinds[title]["(R1 is the only rule naming it)"] = only_rule[title]["R1"]
        per_rule[title]["R11 only (official - recomputed)"] = r11_only
        per_rule[title]["_clean"] = clean
    out.append("### How many clean values a check named\n\n" + md_table(
        ["system", "clean values", "named (official, with R11)", "%", "named by rules other than R11",
         "%", "named only by R11", "%"], summary))
    rules = sorted({r for c in per_rule.values() for r in c if r.startswith("R") and " " not in r},
                   key=lambda r: int(r[1:]))
    rows = []
    for r in rules + ["R11 only (official - recomputed)"]:
        rows.append([r] + [f"{c[r]} ({pct(c[r], c['_clean'])}%)" for c in per_rule.values()])
    out.append("### By rule (share of clean values; a value named by several rules counts for each)\n\n"
               + md_table(["rule"] + list(SYSTEMS.values()), rows))
    rows = [[r] + [only_rule[t][r] for t in SYSTEMS.values()] for r in rules]
    out.append("Named by this rule alone (no other rule but possibly R11):\n\n"
               + md_table(["rule"] + list(SYSTEMS.values()), rows))
    kinds = sorted({k for c in r1_kinds.values() for k in c}, key=lambda k: k.startswith("("))
    out.append("### R1 on clean values, by what the unit text is\n\n" + md_table(
        ["R1 finding"] + list(SYSTEMS.values()),
        [[k] + [r1_kinds[t][k] for t in SYSTEMS.values()] for k in kinds]))
    for t in SYSTEMS.values():
        top = r1_units[t].most_common(10)
        out.append(f"Most frequent R1 units, {t}:\n\n" + md_table(
            ["R1 finding", "unit text", "clean values"], [[k, f"`{u}`", n] for (k, u), n in top]))
    # Detection with and without R1, which names about half of the clean values too.
    rows = []
    for system, title in SYSTEMS.items():
        by = defaultdict(Counter)
        for run in runs(system):
            perturb = run.json("perturb.json")
            for c in perturb["corruptions"]:
                d = set(c["detected_by"])
                by[c["type"]]["detected"] += bool(d)
                by[c["type"]]["R1 only"] += d == {"R1"}
            for name, tt in perturb["metrics"]["by_type"].items():
                by[name]["added"] += tt["added"]
        tot = Counter()
        for name in sorted(by):
            tot.update(by[name])
            b_ = by[name]
            rows.append([title, name, b_["added"], f"{b_['detected']} ({pct(b_['detected'], b_['added'])}%)",
                         b_["R1 only"], f"{b_['detected'] - b_['R1 only']} "
                                        f"({pct(b_['detected'] - b_['R1 only'], b_['added'])}%)"])
        rows.append([title, "**all types**", tot["added"], f"{tot['detected']} ({pct(tot['detected'], tot['added'])}%)",
                     tot["R1 only"], f"{tot['detected'] - tot['R1 only']} "
                                     f"({pct(tot['detected'] - tot['R1 only'], tot['added'])}%)"])
    out.append("### Detection of corrupted values, with and without R1-only detections\n\n" + md_table(
        ["system", "corruption type", "in the record", "detected (official)", "detected by R1 alone",
         "detected by another rule"], rows))
    write("false_alarms", "\n\n".join(out))


if __name__ == "__main__":
    main()
