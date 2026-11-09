#!/usr/bin/env python3
"""
final_report.py - tables, charts and README of the final test-set
evaluation, from the runs listed in results/final/manifest.jsonl.

Reads the copies the runner keeps in results/final/runs/<job key>/
(record.json, summary.json, perturb.json), so the results can be rebuilt
from git alone. Every clean record is scored again here against the final
test labels with the frozen scorer (pvt_agent.eval.score), so all systems
are scored by the same code; the scores saved during the run are not used.

Writes to results/final/:
  main_table.{md,csv}         system x report: mean and min-max over the runs
  overall.{md,csv}            per system, micro-averaged over all test values
  per_property_recall.{md,csv}
  injection.{md,csv}          error injection per corruption type and system
  charts/*.png                charts for the slides
  README.md                   what every table means, with the tables

Usage:
  python scripts/final_report.py
"""

from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import mean

import matplotlib

matplotlib.use("Agg")  # files only, no window
import matplotlib.pyplot as plt  # noqa: E402

from final_eval import MANIFEST, OUT, PROTOCOL, load_done  # noqa: E402
from pvt_agent.eval.score import Counts, score  # noqa: E402
from pvt_agent.labeling import final_path  # noqa: E402
from pvt_agent.schema import ExtractionRecord  # noqa: E402
from pvt_agent.splits import ids_in, load_splits  # noqa: E402

SYSTEMS = ("agent", "rag", "direct")
SYSTEM_NAMES = {"agent": "Agent (v2)", "rag": "Conventional RAG", "direct": "Direct LLM (OCR text)"}
INJECT_SYSTEMS = ("agent_recovery", "agent_norecovery", "rag_rules", "direct_rules")
INJECT_NAMES = {"agent_recovery": "Agent, with recovery", "agent_norecovery": "Agent, no recovery",
                "rag_rules": "RAG record + rules", "direct_rules": "Direct record + rules"}
METRICS = ("value_accuracy", "unit_accuracy", "completeness", "precision", "provenance_accuracy")
METRIC_NAMES = {"value_accuracy": "value", "unit_accuracy": "unit", "completeness": "recall",
                "precision": "precision", "provenance_accuracy": "page"}
COLORS = {"agent": "#2f6db3", "rag": "#e08a2c", "direct": "#7a7a7a",
          "agent_recovery": "#2f6db3", "agent_norecovery": "#9cbbe0",
          "rag_rules": "#e08a2c", "direct_rules": "#7a7a7a"}


@dataclass
class CleanRun:
    """One scored clean run."""

    key: str
    system: str
    report_id: str
    counts: Counts
    by_property: dict[str, Counts]
    submitted: bool
    cost: float
    escalations: int
    extractor_failed: int


def wellbore(rid: str) -> str:
    return load_splits()[rid].wellbore


def load_clean(done: dict[str, dict]) -> list[CleanRun]:
    """Score every finished clean run against the final labels."""
    gold = {rid: ExtractionRecord.load(final_path(rid)) for rid in ids_in("test")}
    runs = []
    for key, rec in sorted(done.items()):
        if rec["phase"] != "clean":
            continue
        folder = OUT / "runs" / key
        record = ExtractionRecord.load(folder / "record.json")
        summary = json.loads((folder / "summary.json").read_text())
        s = score(record, gold[rec["report_id"]])
        if rec["system"] == "agent":
            submitted = bool(summary.get("submitted"))
            escalations = len(summary.get("escalations") or [])
            failed = 0
        else:  # a baseline "submits" when it returns a record with values
            submitted = len(record.values) > 0
            escalations = 0
            failed = int(summary.get("failed_calls") or 0)
        runs.append(CleanRun(key, rec["system"], rec["report_id"], s.overall, s.by_property,
                             submitted, float(summary.get("cost_usd") or 0.0), escalations, failed))
    return runs


def add(total: Counts, c: Counts) -> None:
    for f in ("gold", "pred", "matched", "ignored", "value_ok", "unit_ok", "page_ok"):
        setattr(total, f, getattr(total, f) + getattr(c, f))


def pct(x: float | None) -> str:
    return "–" if x is None else f"{100 * x:.1f}"


def spread(xs: list[float | None], fmt=pct) -> str:
    xs = [x for x in xs if x is not None]
    if not xs:
        return "–"
    if len(xs) == 1:
        return fmt(xs[0])
    return f"{fmt(mean(xs))} ({fmt(min(xs))}–{fmt(max(xs))})"


def money(x: float) -> str:
    return f"${x:.3f}"


def write_table(name: str, head: list[str], rows: list[list[str]]) -> str:
    """Write <name>.csv and <name>.md; returns the markdown table."""
    with (OUT / f"{name}.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(rows)
    md = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    md += ["| " + " | ".join(r) + " |" for r in rows]
    text = "\n".join(md) + "\n"
    (OUT / f"{name}.md").write_text(text)
    return text


# --------------------------------------------------------------------------
# Clean-run tables
# --------------------------------------------------------------------------


def main_table(runs: list[CleanRun]) -> str:
    head = ["system", "report", "runs"] + [METRIC_NAMES[m] for m in METRICS] + \
           ["submit rate", "cost / run", "ask_user"]
    rows = []
    for system in SYSTEMS:
        for rid in ids_in("test"):
            rs = [r for r in runs if r.system == system and r.report_id == rid]
            if not rs:
                continue
            rows.append([SYSTEM_NAMES[system], wellbore(rid), str(len(rs))]
                        + [spread([getattr(r.counts, m) for r in rs]) for m in METRICS]
                        + [pct(mean(r.submitted for r in rs)),
                           spread([r.cost for r in rs], money),
                           spread([float(r.escalations) for r in rs], lambda x: f"{x:.1f}")])
    return write_table("main_table", head, rows)


def overall(runs: list[CleanRun]) -> tuple[str, dict[str, Counts]]:
    head = ["system", "runs", "gold values", "predicted", "matched", "ignored restatements"] + \
           [METRIC_NAMES[m] for m in METRICS] + ["correct recall", "submit rate",
                                                 "mean cost / run", "ask_user total",
                                                 "failed extractor calls"]
    rows, totals = [], {}
    for system in SYSTEMS:
        rs = [r for r in runs if r.system == system]
        if not rs:
            continue
        t = Counts()
        for r in rs:
            add(t, r.counts)
        totals[system] = t
        rows.append([SYSTEM_NAMES[system], str(len(rs)), str(t.gold), str(t.pred), str(t.matched),
                     str(t.ignored)] + [pct(getattr(t, m)) for m in METRICS]
                    + [pct(t.correct_recall), pct(mean(r.submitted for r in rs)),
                       money(mean(r.cost for r in rs)), str(sum(r.escalations for r in rs)),
                       str(sum(r.extractor_failed for r in rs))])
    return write_table("overall", head, rows), totals


def per_property(runs: list[CleanRun]) -> tuple[str, dict[str, dict[str, Counts]]]:
    pooled: dict[str, dict[str, Counts]] = defaultdict(lambda: defaultdict(Counts))
    for r in runs:
        for prop, c in r.by_property.items():
            add(pooled[prop][r.system], c)
    systems = [s for s in SYSTEMS if any(r.system == s for r in runs)]
    head = ["property", "labeled values"] + [f"{SYSTEM_NAMES[s]} recall" for s in systems] + \
           [f"{SYSTEM_NAMES[s]} correct recall" for s in systems]
    rows = []
    # runs per report, to turn pooled gold counts back into the test set's count
    reps = {s: sum(r.system == s for r in runs) / max(len({r.report_id for r in runs
                                                           if r.system == s}), 1)
            for s in systems}
    for prop in sorted(pooled, key=lambda p: -max(c.gold for c in pooled[p].values())):
        g = max(pooled[prop][s].gold / max(reps[s], 1) for s in systems)
        if g == 0:
            continue  # only extras, no labeled values
        rows.append([prop, f"{g:.0f}"] + [pct(pooled[prop][s].completeness) for s in systems]
                    + [pct(pooled[prop][s].correct_recall) for s in systems])
    return write_table("per_property_recall", head, rows), pooled


# --------------------------------------------------------------------------
# Error injection
# --------------------------------------------------------------------------


def injection(done: dict[str, dict]) -> tuple[str, dict]:
    pooled: dict[str, dict[str, dict[str, int]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(int)))
    extra: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    shares: dict[str, list[float]] = defaultdict(list)
    for key, rec in done.items():
        if rec["phase"] != "inject":
            continue
        d = json.loads((OUT / "runs" / key / "perturb.json").read_text())
        system, m = rec["system"], d["metrics"]
        shares[system].append(d["settings"].get("realised_share") or 0.0)
        extra[system]["runs"] += 1
        extra[system]["clean_added"] += m.get("clean_values_added", 0)
        extra[system]["clean_named"] += m.get("clean_values_named_by_checks", 0)
        ff = m.get("false_fix") or {}
        extra[system]["correct_at_add"] += ff.get("correct_at_add", 0)
        extra[system]["false_fixes"] += ff.get("false_fixes", 0)
        for ctype, t in m["by_type"].items():
            for f in ("n", "added", "detected", "scorable", "recovered"):
                pooled[system][ctype][f] += t.get(f) or 0
    systems = [s for s in INJECT_SYSTEMS if s in pooled]
    types = sorted({t for s in systems for t in pooled[s]})
    head = ["corruption type", "system", "corruptions", "in the record", "detected",
            "detection rate", "recoverable", "recovered", "recovery rate"]
    rows = []
    for ctype in types + ["all types"]:
        for s in systems:
            t = defaultdict(int)
            for ty in (types if ctype == "all types" else [ctype]):
                for f, v in pooled[s][ty].items():
                    t[f] += v
            if not t["n"]:
                continue
            agent = s.startswith("agent")
            rows.append([ctype, INJECT_NAMES[s], str(t["n"]), str(t["added"]), str(t["detected"]),
                         pct(t["detected"] / t["added"] if t["added"] else None),
                         str(t["scorable"]) if agent else "–",
                         str(t["recovered"]) if agent else "–",
                         pct(t["recovered"] / t["scorable"] if agent and t["scorable"] else None)])
    text = write_table("injection", head, rows)
    head2 = ["system", "runs", "realised share", "clean values named by a check",
             "false fixes / correct values"]
    rows2 = []
    for s in systems:
        e = extra[s]
        rows2.append([INJECT_NAMES[s], f"{e['runs']:.0f}", spread(shares[s]),
                      pct(e["clean_named"] / e["clean_added"] if e["clean_added"] else None),
                      (f"{e['false_fixes']:.0f} / {e['correct_at_add']:.0f}"
                       if s.startswith("agent") else "–")])
    text2 = write_table("injection_summary", head2, rows2)
    return text + "\n" + text2, pooled


# --------------------------------------------------------------------------
# Charts
# --------------------------------------------------------------------------


def bars(ax, groups: list[str], series: dict[str, list[float | None]], colors: dict[str, str],
         names: dict[str, str]) -> None:
    """Grouped vertical bars with the percentage on top of each bar."""
    n = len(series)
    width = 0.8 / max(n, 1)
    for i, (s, vals) in enumerate(series.items()):
        xs = [g + (i - (n - 1) / 2) * width for g in range(len(groups))]
        ys = [0 if v is None else 100 * v for v in vals]
        b = ax.bar(xs, ys, width * 0.92, color=colors[s], label=names[s])
        ax.bar_label(b, labels=["" if v is None else f"{100 * v:.0f}" for v in vals],
                     fontsize=8, padding=2)
    ax.set_xticks(range(len(groups)), groups)
    ax.set_ylim(0, 110)
    ax.set_ylabel("%")
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, fontsize=9)


def charts(runs: list[CleanRun], totals: dict[str, Counts], pooled_props: dict,
           pooled_inj: dict) -> list[str]:
    folder = OUT / "charts"
    folder.mkdir(exist_ok=True)
    made = []
    systems = [s for s in SYSTEMS if s in totals]

    # 1. Recall and precision by system (micro-averaged).
    fig, ax = plt.subplots(figsize=(7, 4))
    bars(ax, ["recall", "precision", "value accuracy"],
         {s: [totals[s].completeness, totals[s].precision, totals[s].value_accuracy] for s in systems},
         COLORS, SYSTEM_NAMES)
    ax.set_title("Test set: recall, precision and value accuracy by system")
    fig.tight_layout()
    fig.savefig(folder / "recall_precision_by_system.png", dpi=200)
    made.append("charts/recall_precision_by_system.png")

    # 2. Recall per report and system (mean over runs).
    reports = [rid for rid in ids_in("test") if any(r.report_id == rid for r in runs)]
    fig, ax = plt.subplots(figsize=(9, 4))
    bars(ax, [wellbore(r) for r in reports],
         {s: [mean([r.counts.completeness or 0 for r in runs if r.system == s and r.report_id == rid])
              if any(r.system == s and r.report_id == rid for r in runs) else None
              for rid in reports] for s in systems}, COLORS, SYSTEM_NAMES)
    ax.set_title("Recall per test report (mean over runs)")
    fig.tight_layout()
    fig.savefig(folder / "recall_by_report.png", dpi=200)
    made.append("charts/recall_by_report.png")

    # 3. Recovery with vs without recovery, per corruption type.
    if "agent_recovery" in pooled_inj:
        inj = [s for s in ("agent_recovery", "agent_norecovery") if s in pooled_inj]
        types = sorted({t for s in inj for t in pooled_inj[s]})
        def rate(s: str, t: str) -> float | None:
            c = pooled_inj[s].get(t)
            return c["recovered"] / c["scorable"] if c and c["scorable"] else None
        fig, ax = plt.subplots(figsize=(9, 4))
        bars(ax, [t.replace("_", " ") for t in types], {s: [rate(s, t) for t in types] for s in inj},
             COLORS, INJECT_NAMES)
        ax.set_title("Injected errors fixed in the final record: with vs without recovery")
        fig.tight_layout()
        fig.savefig(folder / "recovery_with_without.png", dpi=200)
        made.append("charts/recovery_with_without.png")

    # 4. Per-property recall (horizontal, properties with most labels first).
    props = sorted(pooled_props, key=lambda p: max(c.gold for c in pooled_props[p].values()))
    props = [p for p in props if max(c.gold for c in pooled_props[p].values()) > 0]
    fig, ax = plt.subplots(figsize=(8, 0.45 * len(props) + 1.5))
    h = 0.8 / len(systems)
    for i, s in enumerate(systems):
        ys = [k + (i - (len(systems) - 1) / 2) * h for k in range(len(props))]
        vals = [100 * (pooled_props[p][s].completeness or 0) for p in props]
        ax.barh(ys, vals, h * 0.92, color=COLORS[s], label=SYSTEM_NAMES[s])
    ax.set_yticks(range(len(props)), [p.replace("_", " ") for p in props], fontsize=8)
    ax.set_xlim(0, 105)
    ax.set_xlabel("recall %")
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    ax.set_title("Recall per property (all test runs pooled)")
    fig.tight_layout()
    fig.savefig(folder / "recall_by_property.png", dpi=200)
    made.append("charts/recall_by_property.png")
    plt.close("all")
    return made


# --------------------------------------------------------------------------
# README
# --------------------------------------------------------------------------


README = """# Final test-set evaluation

Protocol `{protocol}`, fixed by Itoro on 2026-11-07 before any system ran
on a test report. All runs are in final mode: the extractor is
`{extractor}` for every system, with no fallback model (a call that stays
rate-limited is a failed extraction). The agent is the frozen
`agent-freeze-v2`, with one documented crash fix (`agent-freeze-v2-fix1`,
below); its tool loop runs on `{agent_model}`. Commits of the runs:
{commits} (each run's summary names its own). Runs listed in `manifest.jsonl`; their records, summaries
and error-injection files are in `runs/<job key>/`. Everything here is
rebuilt by `python scripts/final_report.py`.

The test set is the 8 reports in `data/splits.json` (split "test"),
{n_gold} labeled values in all, double-read and adjudicated by Itoro
(`data/labels/`, `data/labels/LABEL_DECISIONS_TEST.md`).

## Run history

- **Daily quota.** The free extractor allows about 1,000 calls a day.
  It ran out during the injection phase on 2026-11-08: two agent runs on
  34/10-1 lost 5 and 8 extractor calls to HTTP 429. A lost call measures
  the quota, not the system, so a run that lost any call is not counted
  and was run again after the reset (`scripts/final_eval.py`, "Rate
  limits"). No clean run lost a call.
- **Crash fix.** Three rules-only injection jobs on the RAG records of
  34/10-3 crashed in R7: a corrupted value made a correlation input
  negative, which gave a complex number. One agent run
  (`inject/agent_norecovery/34_10_3/s7`) got the same error from one
  `run_checks` call. The fix (`docs/findings.md`, "Bug fixes after the
  freeze") leaves such estimates out and gives identical results on every
  input that didn't crash. All four affected runs were run again at the
  fix; the agent run's first attempt is marked invalid in the manifest.
  No other run hit the error.

## How a value is scored

Every record is scored again here with the frozen scorer
(`src/pvt_agent/eval/score.py`). A predicted value is paired with a
labeled value when the property, the test type and the pressure agree
(the pressure after unit conversion; reservoir conditions ignore the test
type). Then:

- **value**: of the paired values, the share with the right number
  (within 0.5% after conversion to field units).
- **unit**: of the paired values, the share whose unit text matches the
  label up to typography (case, spaces, dots, superscripts).
- **recall**: the share of labeled values that got a pair at all
  ("did the system find it").
- **correct recall**: the share of labeled values found *with* the right
  number: recall and value together.
- **precision**: the share of predicted values that got a pair. A second
  printing of an already-paired value (the same number in other units or
  on another page) is ignored, not counted against precision.
- **page**: of the paired values, the share citing the page the label is
  on (or one of the pages that print it again).

## Tables

**Main table** (`main_table.md`). One row per system and test report.
Each cell is the mean over the 3 runs, with the lowest and highest run in
brackets: a wide bracket means the system is not stable on that report.
*Submit rate* is the share of runs that ended properly: for the agent,
that it called submit; for the baselines, that they returned a record
with values. *Cost* is the paid model cost per run (the extractor is a
free model, so this is the agent's tool-loop model). *ask_user* is how
often the agent wanted to ask the user; in evaluation mode it can't ask,
so these are counted, not answered.

{main}

**Overall** (`overall.md`). One row per system. The counts of all runs
and reports are added up first and the ratios taken once
(micro-average), so a report with many values weighs more than a small
one. *Ignored restatements* are predicted values that only repeat a value
already paired. *Failed extractor calls* are baseline calls that returned
nothing usable.

{overall}

**Per-property recall** (`per_property_recall.md`). Recall and correct
recall per property, all runs of a system pooled. *Labeled values* is
how many labeled values of that property the 8 test reports have.

{per_property}

**Error injection** (`injection.md`, `injection_summary.md`). Each
system's extraction was corrupted on purpose, the same way for every
system (a seeded share of values, about 10%), with five corruption types:
a decimal shifted, two digits swapped, a wrong unit, psig and psia mixed
up, and differential-liberation values given the separator-corrected
basis. For the agent only the first reading of a page is corrupted, so it
can fix an error the way it would fix a real misread: by reading again.

- *corruptions*: values corrupted; *in the record*: of those, how many
  were in the record when the checks ran.
- *detection rate*: of the corrupted values in the record, the share some
  validation check named (a warning or an error) while it was wrong.
- *recovery rate* (agent only): of the corrupted values whose true
  reading matches a label, the share that is correct in the final record.
  The baselines have no recovery step: for them only detection is
  measured, by running the same checks once on their corrupted records.
- *Agent, no recovery* is the same agent with rereads and fixes of
  flagged values blocked: the checks still flag, but nothing is fixed.
  The gap between the two agent rows is what self-correction adds.

The summary table gives the realised share of corrupted values (mean and
range over runs), how often the checks named a value that was *not*
corrupted (their false-alarm share), and the agent's false fixes: correct
values it changed or removed so that they ended up wrong.

{injection}

## Charts (`charts/`)

{charts}
"""


def main() -> int:
    if not MANIFEST.exists():
        raise SystemExit("no results/final/manifest.jsonl yet")
    done = load_done()
    runs = load_clean(done)
    main_md = main_table(runs)
    overall_md, totals = overall(runs)
    prop_md, pooled_props = per_property(runs)
    inj_md, pooled_inj = injection(done)
    made = charts(runs, totals, pooled_props, pooled_inj) if runs else []
    models = {}
    for key in done:
        s = OUT / "runs" / key / "summary.json"
        if done[key]["system"] == "agent" and s.exists():
            models = json.loads(s.read_text()).get("models") or {}
            break
    n_gold = sum(len(ExtractionRecord.load(final_path(r)).values) for r in ids_in("test"))
    commits = sorted({r["commit"][:7] for r in done.values()})
    (OUT / "README.md").write_text(README.format(
        protocol=PROTOCOL, extractor=models.get("extractor_configured", "?"),
        agent_model=models.get("agent", "?"), commits=", ".join(f"`{c}`" for c in commits),
        n_gold=n_gold, main=main_md, overall=overall_md, per_property=prop_md,
        injection=inj_md or "(not run yet)",
        charts="\n".join(f"- `{m}`" for m in made) or "(none yet)"))
    print(f"{len(runs)} clean runs, {sum(r['phase'] == 'inject' for r in done.values())} "
          f"injection runs -> {OUT}")
    print(overall_md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
