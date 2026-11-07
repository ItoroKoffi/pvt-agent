"""
Error-injection evaluation: does the agent notice extraction errors, and
does it fix them?

    python -m pvt_agent.eval.perturb_eval --report 6407/9-1 --final
    python -m pvt_agent.eval.perturb_eval --report 6407/9-1 --final --no-recovery
    python -m pvt_agent.eval.perturb_eval --report 6407/9-1 --baseline runs/rag-...

Agent runs. The agent runs as usual (frozen prompts, rules, loop), but its
extract_from_page goes through CorruptingToolbox, which corrupts a share
of the candidates the extractor returns, with the single-value corruptors
of validation.perturb (decimal shift, digit swap, unit swap, psig/psia
mix-up, DL/corrected basis swap). Only the first reading of a page is
corrupted: any later reading of it (a targeted reread, a focused reread)
returns the extractor's true reading, so a corruption can be recovered
the way a real misread is, by looking again. Every corruption is written
to the run's trace ("corruption": candidate, page, corruption_type,
original, corrupted).

Which values. A value is corrupted when a hash of (seed, page, property,
row pressure, number) falls below `share`; the hash also picks the type
among those that apply to the value. So the same value is corrupted the
same way in every run and system that reads it the same: the run with
recovery, the run without, and the baselines. The share is therefore
`share` in expectation; the realised share is reported.

Metrics, per corruption type:
    detection   the corrupted value was named by a warning or error of some
                check (run_checks, or the checks submit runs) while it was
                still corrupted; out of corruptions added to the record
    recovery    the label the true reading matches is matched with the right
                value and unit in the final record, and the corrupted
                reading is not in it; out of corruptions whose true reading
                matches a label (the others can't be scored)
    false fix   (all types together) a value that was NOT corrupted and was
                correct when added, then updated or removed by the agent,
                and whose label is not correctly matched at the end; out of
                all such correct values
Also reported: the share of uncorrupted values that some check named (the
checks' false alarms, for reading the detection rate).

Ablation (--no-recovery). The same corruption, but the agent can't
recover: rereads of a page are refused, and a value some check named can
only get flags, not other changes or removal. The checks still run and
flag. The difference to the normal run is what self-correction adds
beyond detection.

Baselines (--baseline <run dir>). The same corruption is applied to a
baseline's record.json (a page's values are one batch, as one extraction
is for the agent; values without a page are left alone), then the rules
run once. That gives detection without any recovery.

Output: runs/<run_id>/perturb.json (settings, every corruption, metrics);
the per-type table is printed. Dev reports only during development (the
split rule): this checks that the evaluation works; its numbers come from
the test set.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from pvt_agent import llm
from pvt_agent.agent.harness import RunConfig, run_agent
from pvt_agent.agent.state import describe
from pvt_agent.agent.tools import Toolbox
from pvt_agent.eval.score import score
from pvt_agent.labeling import final_path
from pvt_agent.pages import PageStore
from pvt_agent.paths import RUNS_DIR
from pvt_agent.run import resolve_report
from pvt_agent.schema import ExtractionRecord, PVTValue
from pvt_agent.splits import load_splits
from pvt_agent.validation.perturb import VALUE_CORRUPTORS
from pvt_agent.validation.rules import Severity, run_checks

DEFAULT_SHARE = 0.10
DEFAULT_SEED = 7
# Fields that make a value "the same reading" (provenance details aside).
READING_FIELDS = ("property", "value", "unit_as_printed", "test_type", "pressure", "temperature")


# --------------------------------------------------------------------------
# Choosing and applying corruptions
# --------------------------------------------------------------------------


@dataclass
class Corruption:
    """One corrupted value and what became of it."""

    n: int
    type: str
    page: int
    description: str
    original: dict[str, Any]  # PVTValue dump: the extractor's true reading
    corrupted: dict[str, Any]  # what the agent (or the rules) got instead
    candidate: str | None = None  # agent runs: candidate id; baselines: value index
    detected_by: list[str] = field(default_factory=list)  # rule ids, while still corrupted


class Corruptor:
    """Decides, per value, whether and how to corrupt it (see the module docstring)."""

    def __init__(self, seed: int = DEFAULT_SEED, share: float = DEFAULT_SHARE) -> None:
        self.seed, self.share = seed, share
        self.seen = 0  # values offered
        self.done: list[Corruption] = []

    def _draw(self, v: PVTValue) -> float:
        p = f"{v.pressure.value:g}" if v.pressure else "-"
        key = f"{self.seed}|{v.provenance.page}|{v.property.value}|{p}|{v.value}"
        return int(hashlib.sha256(key.encode()).hexdigest()[:12], 16) / 16 ** 12

    def maybe_corrupt(self, v: PVTValue, page_values: list[PVTValue]) -> Corruption | None:
        """A Corruption of `v` (not applied to anything yet), or None."""
        self.seen += 1
        draw = self._draw(v)
        if draw >= self.share:
            return None
        rng = random.Random(f"{self.seed}|{draw}")  # same value -> same type and change
        types = list(VALUE_CORRUPTORS)
        rng.shuffle(types)
        for name in types:
            out = VALUE_CORRUPTORS[name](v, rng, page_values)
            if out is not None:
                new, text = out
                c = Corruption(len(self.done) + 1, name, v.provenance.page, text,
                               v.model_dump(mode="json"), new.model_dump(mode="json"))
                self.done.append(c)
                return c
        return None


def reading(v: PVTValue | dict[str, Any]) -> tuple:
    """The fields that make two values the same reading."""
    d = v.model_dump(mode="json") if isinstance(v, PVTValue) else v
    return tuple(json.dumps(d.get(f), sort_keys=True) for f in READING_FIELDS)


def flagged_by(record: ExtractionRecord, ocr) -> dict[int, list[str]]:
    """Value index -> rule ids of the warnings and errors that name it."""
    out: dict[int, list[str]] = defaultdict(list)
    for r in run_checks(record, ocr=ocr).results:
        if r.severity != Severity.INFO:
            for i in r.values:
                if r.rule_id not in out[i]:
                    out[i].append(r.rule_id)
    return out


class CorruptingToolbox(Toolbox):
    """The agent's Toolbox with corrupted first readings (and, with
    recovery=False, no way to fix what the checks name)."""

    def __init__(self, *args: Any, corruptor: Corruptor, recovery: bool = True,
                 **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.corruptor, self.recovery = corruptor, recovery
        self.at_add: dict[str, PVTValue] = {}  # value id -> the value as it was added
        self.ever_flagged: dict[str, list[str]] = defaultdict(list)  # value id -> rule ids

    def tool_extract_from_page(self, page: int, focus: str | None = None,
                               target: dict[str, Any] | None = None) -> dict[str, Any]:
        page = int(page)
        first = page not in self.extractions  # no successful reading of this page yet
        if not first and not self.recovery:
            return {"error": "rereading pages is disabled in this run; flag any doubt "
                             "with update_value flags instead"}
        before = set(self.candidates)
        out = super().tool_extract_from_page(page, focus, target)
        if not first or "error" in out:
            return out
        new = [c for c in self.candidates if c not in before]
        batch = [self.candidates[c] for c in new]
        for c in new:
            hit = self.corruptor.maybe_corrupt(self.candidates[c], batch)
            if hit:
                hit.candidate = c
                self.candidates[c] = PVTValue.model_validate(hit.corrupted)
                # "type" is the trace's own key, so the corruption type is renamed.
                event = asdict(hit)
                event["corruption_type"] = event.pop("type")
                self.on_event("corruption", event)
        out["candidates"] = [describe(c, self.candidates[c]) for c in new]
        return out

    def tool_add_values(self, reason: str, candidate_ids: list[str] | None = None,
                        page: int | None = None) -> dict[str, Any]:
        out = super().tool_add_values(reason, candidate_ids, page)
        for vid in out.get("added", {}).values():
            self.at_add[vid] = self.record.get(vid)
        return out

    def _blocked(self, value_id: str, changes: dict[str, Any] | None) -> dict[str, Any] | None:
        if self.recovery or value_id not in self.ever_flagged:
            return None
        if changes is not None and set(changes) == {"flags"}:
            return None
        return {"error": f"{value_id} was named by a check; in this run such a value can only "
                         "get flags (update_value with changes {'flags': [...]})"}

    def tool_update_value(self, value_id: str, changes: dict[str, Any], reason: str) -> dict[str, Any]:
        return self._blocked(value_id, changes) or super().tool_update_value(value_id, changes, reason)

    def tool_remove_value(self, value_id: str, reason: str) -> dict[str, Any]:
        return self._blocked(value_id, None) or super().tool_remove_value(value_id, reason)

    def _note_checks(self) -> None:
        """Record which values the checks name now (and which corruptions,
        if those values are still corrupted)."""
        ids = self.record.ids()
        named = flagged_by(self.record.to_record(created_by="pvt-agent (working)"), self._ocr)
        for i, rules in named.items():
            for r in rules:
                if r not in self.ever_flagged[ids[i]]:
                    self.ever_flagged[ids[i]].append(r)
        for c in self.corruptor.done:
            vid = self.added_as.get(c.candidate or "")
            if vid in ids and reading(self.record.get(vid)) == reading(c.corrupted):
                for r in named.get(ids.index(vid), []):
                    if r not in c.detected_by:
                        c.detected_by.append(r)

    def tool_run_checks(self) -> dict[str, Any]:
        self._note_checks()
        return super().tool_run_checks()

    def tool_submit(self, notes: str | None = None) -> dict[str, Any]:
        if len(self.record):
            self._note_checks()
        return super().tool_submit(notes)


# --------------------------------------------------------------------------
# Scoring the outcome
# --------------------------------------------------------------------------


def _gold_index(v: PVTValue, gold: ExtractionRecord) -> int | None:
    """The label a value correctly reads (value and unit right), or None."""
    one = gold.model_copy(update={"values": [v], "created_by": "probe"})
    pairs = score(one, gold).pairs
    return pairs[0].gold if pairs and pairs[0].value_ok and pairs[0].unit_ok else None


def _correct_golds(final: ExtractionRecord, gold: ExtractionRecord) -> set[int]:
    return {p.gold for p in score(final, gold).pairs if p.value_ok and p.unit_ok}


def _rate(n: int, d: int) -> float | None:
    return round(n / d, 3) if d else None


def agent_metrics(tools: CorruptingToolbox, final: ExtractionRecord,
                  gold: ExtractionRecord | None) -> dict[str, Any]:
    """Detection, recovery and false fixes of one corrupted agent run."""
    corrupted_cands = {c.candidate for c in tools.corruptor.done}
    corrupted_vids = {tools.added_as[c] for c in corrupted_cands if c in tools.added_as}
    final_readings = {reading(v) for v in final.values}
    correct = _correct_golds(final, gold) if gold else set()
    by_type: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for c in tools.corruptor.done:
        t = by_type[c.type]
        t["n"] += 1
        added = c.candidate in tools.added_as
        t["added"] += added
        t["detected"] += added and bool(c.detected_by)
        if gold is None:
            continue
        gi = _gold_index(PVTValue.model_validate(c.original), gold)
        if gi is None:
            continue
        t["scorable"] += 1
        t["recovered"] += gi in correct and reading(c.corrupted) not in final_readings

    out: dict[str, Any] = {"by_type": {}}
    for name, t in sorted(by_type.items()):
        out["by_type"][name] = dict(t) | {
            "detection_rate": _rate(t["detected"], t["added"]),
            "recovery_rate": _rate(t["recovered"], t["scorable"]) if gold else None}

    clean = [vid for vid in tools.at_add if vid not in corrupted_vids]
    out["clean_values_added"] = len(clean)
    out["clean_values_named_by_checks"] = sum(vid in tools.ever_flagged for vid in clean)
    if gold is not None:
        final_ids = set(tools.record.ids())
        correct_at_add = [(vid, gi) for vid in clean
                          if (gi := _gold_index(tools.at_add[vid], gold)) is not None]
        changed = [(vid, gi) for vid, gi in correct_at_add if vid not in final_ids
                   or reading(tools.record.get(vid)) != reading(tools.at_add[vid])]
        fixes = [vid for vid, gi in changed if gi not in correct]
        out["false_fix"] = {"correct_at_add": len(correct_at_add), "changed": len(changed),
                            "false_fixes": len(fixes), "rate": _rate(len(fixes), len(correct_at_add)),
                            "values": fixes}
    return out


def baseline_metrics(record: ExtractionRecord, corruptor: Corruptor, store: PageStore,
                     report_id: str) -> tuple[ExtractionRecord, dict[str, Any]]:
    """Corrupt a baseline record as the agent's readings are, then run the
    rules once: detection without recovery."""
    values = list(record.values)
    by_page: dict[int, list[int]] = defaultdict(list)
    for i, v in enumerate(values):
        if v.provenance.page is not None:
            by_page[v.provenance.page].append(i)
    for page, idxs in sorted(by_page.items()):
        batch = [values[i] for i in idxs]
        for i in idxs:
            hit = corruptor.maybe_corrupt(values[i], batch)
            if hit:
                hit.candidate = str(i)
                values[i] = PVTValue.model_validate(hit.corrupted)
    corrupted = record.model_copy(update={"values": values})

    def ocr(page: int | None) -> str | None:
        return None if page is None else store.text(report_id, page)

    named = flagged_by(corrupted, ocr)
    hit_idx = set()
    by_type: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for c in corruptor.done:
        i = int(c.candidate or -1)
        hit_idx.add(i)
        c.detected_by = list(named.get(i, []))
        t = by_type[c.type]
        t["n"] += 1
        t["added"] += 1
        t["detected"] += bool(c.detected_by)
    clean = [i for i in range(len(values)) if i not in hit_idx]
    return corrupted, {
        "by_type": {name: dict(t) | {"detection_rate": _rate(t["detected"], t["n"]),
                                     "recovery_rate": None}
                    for name, t in sorted(by_type.items())},
        "clean_values_added": len(clean),
        "clean_values_named_by_checks": sum(i in named for i in clean)}


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------


def table(metrics: dict[str, Any], settings: dict[str, Any]) -> str:
    """The per-type metrics as fixed-width text, headed by the realised
    corrupted share (the hash makes the nominal share an expectation only)."""
    def pct(x: float | None) -> str:
        return "    -" if x is None else f"{100 * x:5.0f}"

    head = f"{'type':<22}{'n':>4}{'added':>6}{'det':>5}{'det%':>6}{'score':>6}{'rec':>5}{'rec%':>6}"
    share = settings.get("realised_share")
    rows = [f"corrupted {settings['corrupted']} of {settings['values_offered']} values offered: "
            f"realised share {'-' if share is None else f'{share:.1%}'} "
            f"(nominal {settings['share']:.0%}, seed {settings['seed']})", head, "-" * len(head)]
    tot: dict[str, int] = defaultdict(int)
    for name, t in metrics["by_type"].items():
        for k in ("n", "added", "detected", "scorable", "recovered"):
            tot[k] += t.get(k, 0)
        rows.append(f"{name:<22}{t['n']:>4}{t['added']:>6}{t['detected']:>5}"
                    f"{pct(t['detection_rate']):>6}{t.get('scorable', 0):>6}"
                    f"{t.get('recovered', 0):>5}{pct(t['recovery_rate']):>6}")
    has_rec = any(t["recovery_rate"] is not None for t in metrics["by_type"].values())
    rows.append(f"{'ALL':<22}{tot['n']:>4}{tot['added']:>6}{tot['detected']:>5}"
                f"{pct(_rate(tot['detected'], tot['added'])):>6}{tot['scorable']:>6}"
                f"{tot['recovered']:>5}"
                f"{pct(_rate(tot['recovered'], tot['scorable']) if has_rec else None):>6}")
    rows.append(f"clean values named by a check: {metrics['clean_values_named_by_checks']} of "
                f"{metrics['clean_values_added']}")
    if "false_fix" in metrics:
        ff = metrics["false_fix"]
        rows.append(f"false fixes: {ff['false_fixes']} of {ff['correct_at_add']} correct values "
                    f"({ff['changed']} of them changed by the agent)")
    return "\n".join(rows)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Error-injection evaluation (see module docstring).")
    p.add_argument("--report", required=True, help="report_id or wellbore")
    p.add_argument("--final", action="store_true", help="use EXTRACTOR_MODEL (final evaluation)")
    p.add_argument("--allow-test", action="store_true", help="final evaluation only")
    p.add_argument("--share", type=float, default=DEFAULT_SHARE)
    p.add_argument("--seed", type=int, default=DEFAULT_SEED)
    p.add_argument("--no-recovery", action="store_true", help="ablation: checks flag, agent can't fix")
    p.add_argument("--baseline", type=Path, help="a baseline run folder: corrupt its record, run the rules")
    args = p.parse_args(argv)

    rid = resolve_report(args.report, args.allow_test)
    info = load_splits()[rid]
    store = PageStore(allow_test=args.allow_test)
    labels = final_path(rid)
    gold = ExtractionRecord.load(labels) if labels.exists() else None
    corruptor = Corruptor(args.seed, args.share)
    settings = {"report_id": rid, "seed": args.seed, "share": args.share}

    if args.baseline:
        record = ExtractionRecord.load(args.baseline / "record.json")
        if record.report_id != rid:
            raise SystemExit(f"{args.baseline} is a run on {record.report_id}, not {rid}")
        run_dir = RUNS_DIR / f"perturb-{args.baseline.name}-{datetime.now():%Y%m%d-%H%M%S}"
        run_dir.mkdir(parents=True)
        corrupted, metrics = baseline_metrics(record, corruptor, store, rid)
        corrupted.save(run_dir / "record.json")
        settings |= {"system": "baseline", "baseline_run": str(args.baseline), "cost_usd": 0.0}
    else:
        llm.set_final_mode(args.final)
        llm.print_balance()
        holder: dict[str, CorruptingToolbox] = {}

        def factory(*a: Any, **kw: Any) -> CorruptingToolbox:
            holder["tools"] = CorruptingToolbox(*a, corruptor=corruptor,
                                                recovery=not args.no_recovery, **kw)
            return holder["tools"]

        kind = "norecovery" if args.no_recovery else "agent"
        result = run_agent(rid, store, RunConfig("eval"), wellbore=info.wellbore,
                           document_name=info.document_name, toolbox_factory=factory,
                           run_id=f"perturb-{kind}-{datetime.now():%Y%m%d-%H%M%S}")
        run_dir = result.run_dir
        metrics = agent_metrics(holder["tools"], result.record, gold)
        settings |= {"system": kind, "status": result.status, "steps": result.steps,
                     "cost_usd": round(result.cost, 6)}
        llm.print_balance()

    settings["values_offered"] = corruptor.seen
    settings["corrupted"] = len(corruptor.done)
    settings["realised_share"] = _rate(len(corruptor.done), corruptor.seen)
    out = {"settings": settings, "metrics": metrics,
           "corruptions": [asdict(c) for c in corruptor.done]}
    (run_dir / "perturb.json").write_text(json.dumps(out, indent=2))
    print(json.dumps(settings))
    print(table(metrics, settings))
    print(f"-> {run_dir / 'perturb.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
