"""
Sensitivity rescore: 15/9-19 A with the label issues found after the
evaluation (docs/error_analysis.md, "Label issues found after evaluation").

Post-hoc and separate from the official results: the label file
data/labels/3145_15_9_19_A_COMPLETION_REPORT.json is NOT changed. The
corrected labels exist only in memory here, and every system's clean
records are rescored with the frozen scorer against them.

What the page images show (checked 2026-11-09, p.39 and p.33):
  - Oil density: p.39 prints "720 kg/m3" for both 2A and 2B. The label is
    right; the systems' 726 is a misread. No correction.
  - p.33 (3.2 Temperature Analysis): "the temperature in the reservoir of
    approximately 112.3 °C has been collected from the flowing temperature
    during the test 2". The report adopts 112.3 °C as the reservoir
    temperature; the labels have no reservoir temperature.
  - p.39 prints "Bottom hole flowing pressure / temperature 210 bar /
    112.3 °C | 326.5 bar / 110.8 °C" in one cell per test. The labels keep
    both pressures as reservoir_pressure (decision D2) and neither
    temperature (reservoir_temperature_explicit).

Variants (each applied on top of the official labels):
  minimal    add the p.33 reservoir temperature 112.3 °C
  strict     minimal, and drop the two flowing pressures: like the
             temperatures, nothing calls them reservoir pressure
  inclusive  keep the flowing pressures and add the flowing temperatures
             112.3 and 110.8 °C as reservoir_temperature (D2 applied to
             both halves of the cell); the p.33 statement is the same
             112.3, so p.33 goes into that label's also_on_pages

Run: python analysis/sensitivity_15_9_19A.py  (writes analysis/out/sensitivity_15_9_19A.md)
"""

from __future__ import annotations

from collections import defaultdict

from common import gold, md_table, pct, runs, write

from pvt_agent.eval.score import Counts, score
from pvt_agent.schema import ExtractionRecord, PVTValue

REPORT = "3145_15_9_19_A_COMPLETION_REPORT"
SYSTEMS = {"agent": "Agent (v2)", "rag": "Conventional RAG", "direct": "Direct LLM"}
TABLE = "Table 3.2 Summary of measured values from test 2A&2B"
CELL = "Bottom hole flowing pressure / temperature 210 bar / 112.3 °C 326.5 bar / 110.8 °C"
P33 = ("the temperature in the reservoir of approximately 112.3 °C has been collected from "
       "the flowing temperature during the test 2.")


def temperature(value: float, sample: str | None, page: int, snippet: str, basis: str,
                also: list[int], table: str | None) -> PVTValue:
    """A reservoir_temperature label as the conventions write one (test type
    UNKNOWN: reservoir_conditions_unknown)."""
    return PVTValue.model_validate({
        "property": "reservoir_temperature", "value": value, "unit_as_printed": "°C",
        "test_type": "UNKNOWN", "pressure": None, "temperature": None, "basis": basis,
        "sample_id": sample, "flags": [], "label_source": "adjudicated_by_itoro",
        "provenance": {"file": f"{REPORT}.pdf", "page": page, "table_label": table,
                       "raw_snippet": snippet, "extraction_method": "vision",
                       "also_on_pages": also}})


def variants() -> dict[str, ExtractionRecord]:
    official = gold(REPORT)
    p33 = temperature(112.3, None, 33, P33, "temperature in the reservoir, from the test 2 flowing "
                      "temperature (post-hoc sensitivity)", [], "3.2 Temperature Analysis")
    flowing_p = [v for v in official.values if v.property.value == "reservoir_pressure"
                 and "flowing" in (v.basis or "")]
    assert len(flowing_p) == 2
    out = {"official": official,
           "minimal": official.model_copy(update={"values": official.values + [p33]}),
           "strict": official.model_copy(update={"values": [v for v in official.values
                                                            if v not in flowing_p] + [p33]})}
    inclusive = [temperature(112.3, "DST 2A", 39, CELL, "bottom hole flowing temperature during the "
                             "test (post-hoc sensitivity)", [33], TABLE),
                 temperature(110.8, "DST 2B", 39, CELL, "bottom hole flowing temperature during the "
                             "test (post-hoc sensitivity)", [], TABLE)]
    out["inclusive"] = official.model_copy(update={"values": official.values + inclusive})
    return out


def add(a: Counts, b: Counts) -> None:
    for f in ("gold", "pred", "matched", "value_ok", "unit_ok", "page_ok", "ignored"):
        setattr(a, f, getattr(a, f) + getattr(b, f))


def main() -> None:
    labels = variants()
    report_rows, overall_rows = [], []
    for system, title in SYSTEMS.items():
        on_report = {name: Counts() for name in labels}
        others = Counts()  # the other 7 reports: the official labels in every variant
        for run in runs(system):
            rec = run.record()
            if run.report_id != REPORT:
                add(others, score(rec, gold(run.report_id)).overall)
                continue
            for name, g in labels.items():
                add(on_report[name], score(rec, g).overall)
        for name, c in on_report.items():
            m = c.metrics()
            report_rows.append([title, name, c.gold // 3, c.pred, c.matched, pct(m["completeness"], 1),
                                pct(m["correct_recall"], 1), pct(m["precision"], 1)])
            tot = Counts()
            add(tot, others)
            add(tot, c)
            mt = tot.metrics()
            overall_rows.append([title, name, tot.gold, pct(mt["completeness"], 1),
                                 pct(mt["correct_recall"], 1), pct(mt["precision"], 1)])
    out = ["### 15/9-19 A, 3 clean runs per system pooled\n\n" + md_table(
        ["system", "labels", "labeled values", "predicted", "matched", "recall", "correct recall",
         "precision"], report_rows)]
    out.append("### All 8 test reports, micro-averaged (only 15/9-19 A's labels differ)\n\n" + md_table(
        ["system", "labels", "labeled values (x3 runs)", "recall", "correct recall", "precision"],
        overall_rows))
    write("sensitivity_15_9_19A", "\n\n".join(out))


if __name__ == "__main__":
    main()
