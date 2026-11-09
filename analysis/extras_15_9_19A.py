"""
Post-hoc analysis 6: why precision is low on 15/9-19 A (about 46% for the
agent and RAG).

15/9-19 A is a completion report; its 15 labels all come from one summary
table (p.39). Every predicted value the frozen scorer left unmatched (an
"extra") is classified here, using only the records and the labels (no
page is opened):

  a. a target property the labels left out
     (a reservoir temperature called that in the text)
  b. a non-target value under the labeling conventions
     (bottom-hole flowing temperatures: reservoir_temperature_explicit)
  c. a wrong value: matches no label, and no other class applies
  d. a labeled value with another test type: same property and number
     as a label (scorer.value_matches), but the label's test type differs,
     so the scorer can't pair them. Not one of the three asked-for classes,
     but most extras on this report are this.

Labels are not changed.

Run: python analysis/extras_15_9_19A.py  (writes analysis/out/extras_15_9_19A.md)
"""

from __future__ import annotations

from collections import Counter, defaultdict

from common import gold, md_table, runs, write

from pvt_agent.eval.score import score, value_matches
from pvt_agent.schema import PVTProperty as P

CLASSES = ["a. target property the labels left out", "b. non-target under the conventions",
           "c. wrong value", "d. labeled value, other test type"]
# The label notes: "Bottom hole flowing temperatures (112.3, 110.8 °C) are not
# called reservoir temperature and are not labeled (reservoir_temperature_explicit)".
FLOWING_TEMPS_C = (112.3, 110.8)
SYSTEMS = {"agent": "Agent (v2)", "rag": "Conventional RAG", "direct": "Direct LLM"}


def classify(v, labels) -> tuple[str, str]:
    """(class, the label it relates to or why)."""
    same = [g for g in labels.values if g.property == v.property and value_matches(g, v)]
    if same:
        g = same[0]
        return CLASSES[3], f"label {g.test_type.value}, predicted {v.test_type.value}"
    text = f"{v.provenance.raw_snippet or ''} {v.basis or ''}".lower()
    if v.property == P.RESERVOIR_TEMPERATURE and "in the reservoir" in text:
        return CLASSES[0], "the text calls it the temperature in the reservoir"
    if v.property == P.RESERVOIR_TEMPERATURE and (
            "flowing" in text or any(abs(v.value - t) < 0.05 for t in FLOWING_TEMPS_C)):
        return CLASSES[1], "bottom-hole flowing temperature"
    return CLASSES[2], "no label has this number"


def main() -> None:
    counts = {s: Counter() for s in SYSTEMS}
    detail = defaultdict(Counter)
    totals = {}
    for system in SYSTEMS:
        pred = matched = 0
        for run in runs(system):
            if run.wellbore != "15/9-19 A":
                continue
            rec, labels = run.record(), gold(run.report_id)
            sc = score(rec, labels)
            pred += sc.overall.pred
            matched += sc.overall.matched
            for i in sc.extra:
                v = rec.values[i]
                cls, why = classify(v, labels)
                counts[system][cls] += 1
                detail[(cls, why, v.property.value, f"{v.value:g} {v.unit_as_printed or ''}".strip(),
                        f"p.{v.provenance.page}")][system] += 1
        totals[system] = (pred, matched)
    rows = [[c] + [counts[s][c] for s in SYSTEMS] for c in CLASSES]
    rows.append(["extras (3 runs)"] + [sum(counts[s].values()) for s in SYSTEMS])
    rows.append(["predicted / matched (3 runs)"] + [f"{p} / {m}" for p, m in totals.values()])
    rows.append(["precision if d. were paired"] + [
        f"{100 * (m + counts[s][CLASSES[3]]) / p:.1f}" if p else "–"
        for s, (p, m) in totals.items()])
    out = ["### Extras on 15/9-19 A, all 3 runs per system\n\n" + md_table(
        ["class"] + list(SYSTEMS.values()), rows)]
    out.append("### Every extra\n\n" + md_table(
        ["class", "why", "property", "value", "page"] + list(SYSTEMS.values()),
        [[c.split(".")[0], why, prop, val, page] + [n[s] for s in SYSTEMS]
         for (c, why, prop, val, page), n in sorted(detail.items())]))
    write("extras_15_9_19A", "\n\n".join(out))


if __name__ == "__main__":
    main()
