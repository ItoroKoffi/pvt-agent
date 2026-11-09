"""
Shared loading for the post-hoc error analysis of the final evaluation.

Read-only: nothing here changes the agent, the rules, the scorer, the
labels or results/final. The analysis reads

  - results/final/manifest.jsonl (through scripts/final_eval.load_done, so
    the same runs count as in the official tables),
  - each run's folder under runs/ (gitignored, local): trace.jsonl,
    perturb.json, record.json, summary.json,
  - the final labels in data/labels/.

It never opens test-report pages or their OCR text. R11 (the OCR cross
check) can therefore not be re-run here; where flags are recomputed, R11 is
left out and the official count fills the gap (see false_alarms.py).

Replay. The agent's working record is rebuilt from the trace's
record_change events (each holds the full value before and after). A check
point (run_checks, submit, the harness's forced submit) sees every change
made before the call: a change's own time stamp ("at") is compared with the
tool call's event time, which is written after the call returns.
"""

from __future__ import annotations

import ast
import json
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))  # final_eval (the official run list)

from final_eval import load_done  # noqa: E402

from pvt_agent.labeling import final_path  # noqa: E402
from pvt_agent.schema import ExtractionRecord, PVTValue  # noqa: E402
from pvt_agent.splits import load_splits  # noqa: E402
from pvt_agent.validation.rules import Severity, run_checks  # noqa: E402

OUT = ROOT / "analysis" / "out"
AGENT_SYSTEMS = ("agent", "agent_recovery", "agent_norecovery")


# --------------------------------------------------------------------------
# Runs
# --------------------------------------------------------------------------


@dataclass
class Run:
    """One official run of the final evaluation."""

    key: str  # job key, e.g. inject/agent_recovery/7_8_3/s7
    system: str  # agent | rag | direct | agent_recovery | agent_norecovery | rag_rules | direct_rules
    report_id: str
    rep: int | None
    seed: int | None
    run_dir: Path  # runs/<run_id> (local, gitignored)

    @property
    def wellbore(self) -> str:
        return wellbore(self.report_id)

    def json(self, name: str) -> dict[str, Any]:
        return json.loads((self.run_dir / name).read_text())

    def record(self) -> ExtractionRecord:
        return ExtractionRecord.load(self.run_dir / "record.json")


def runs(*systems: str) -> list[Run]:
    """The runs that count in results/final, optionally only some systems,
    sorted by system, report and rep/seed."""
    out = [Run(k, r["system"], r["report_id"], r.get("rep"), r.get("seed"), Path(r["run_dir"]))
           for k, r in load_done().items() if not systems or r["system"] in systems]
    return sorted(out, key=lambda r: (r.system, r.wellbore, r.rep or 0, r.seed or 0))


@lru_cache(maxsize=None)
def wellbore(report_id: str) -> str:
    return load_splits()[report_id].wellbore


@lru_cache(maxsize=None)
def gold(report_id: str) -> ExtractionRecord:
    return ExtractionRecord.load(final_path(report_id))


def ids_of_split(split: str) -> list[str]:
    return [rid for rid, info in load_splits().items() if info.split == split]


# --------------------------------------------------------------------------
# Traces
# --------------------------------------------------------------------------


def _parse(text: Any) -> Any:
    """A trace field: JSON (tool results), a Python repr (tool arguments,
    corruption dumps) or already a value."""
    if not isinstance(text, str):
        return text
    for parse in (json.loads, ast.literal_eval):
        try:
            return parse(text)
        except (ValueError, SyntaxError):
            continue
    return text


@dataclass
class Event:
    """One trace event with its fields parsed."""

    type: str
    t: str  # when the event was written
    step: int | None
    raw: dict[str, Any]
    name: str | None = None  # tool calls
    args: dict[str, Any] = field(default_factory=dict)
    result: Any = None
    change: dict[str, Any] | None = None  # record_change


def trace(run: Run) -> list[Event]:
    """The run's trace.jsonl as parsed events (agent runs only)."""
    out = []
    for line in (run.run_dir / "trace.jsonl").read_text().splitlines():
        d = json.loads(line)
        step = d.get("step")
        e = Event(d["type"], d["t"], int(step) if step not in (None, "None") else None, d)
        if e.type == "tool_call":
            e.name = d["name"]
            e.args = _parse(d.get("arguments")) or {}
            e.result = _parse(d.get("result"))
        elif e.type == "record_change":
            e.change = d["change"] if isinstance(d["change"], dict) else _parse(d["change"])
        elif e.type == "forced_submit":
            e.name = "forced_submit"
            e.result = _parse(d.get("result"))
        out.append(e)
    return out


CHECK_POINTS = ("run_checks", "submit", "forced_submit")


@dataclass
class Snapshot:
    """The working record at one check point."""

    event: Event
    ids: list[str]  # value ids in record order
    values: dict[str, dict[str, Any]]  # value id -> PVTValue dump

    def record(self, report_id: str) -> ExtractionRecord:
        return ExtractionRecord(report_id=report_id, created_by="analysis replay",
                                values=[PVTValue.model_validate(self.values[i]) for i in self.ids])


def replay(events: list[Event]) -> Iterator[Snapshot]:
    """The working record at each check point, in order."""
    changes = sorted((e for e in events if e.change), key=lambda e: e.change["at"])
    checks = sorted((e for e in events if e.name in CHECK_POINTS), key=lambda e: e.t)
    values: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    k = 0
    for chk in checks:
        while k < len(changes) and changes[k].change["at"] < chk.t:
            ch = changes[k].change
            vid = ch["value_id"]
            if ch["action"] == "remove":
                values.pop(vid, None)
                order.remove(vid)
            else:
                if vid not in values:
                    order.append(vid)
                values[vid] = ch["after"]
            k += 1
        yield Snapshot(chk, list(order), dict(values))


def history(events: list[Event]) -> dict[str, list[dict[str, Any]]]:
    """Value id -> its changes in order (add, update, remove), each with the step."""
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in sorted((e for e in events if e.change), key=lambda e: e.change["at"]):
        out[e.change["value_id"]].append(e.change | {"step": e.step})
    return out


def added_as(events: list[Event]) -> dict[str, str]:
    """Candidate id -> value id, from add_values results."""
    out: dict[str, str] = {}
    for e in events:
        if e.name == "add_values" and isinstance(e.result, dict):
            out.update(e.result.get("added") or {})
    return out


def shown_findings(e: Event) -> list[dict[str, Any]]:
    """The findings a check point showed the agent (run_checks: at most 40;
    a refused submit: its error messages, without value ids parsed)."""
    if isinstance(e.result, dict):
        return list(e.result.get("findings") or [])
    return []


def flags_without_r11(record: ExtractionRecord) -> dict[int, list[str]]:
    """Value index -> rule ids of warnings and errors naming it; every rule but
    R11 (which needs the page OCR, not opened here). Same definition as
    perturb_eval.flagged_by."""
    out: dict[int, list[str]] = defaultdict(list)
    for r in run_checks(record).results:
        if r.severity != Severity.INFO:
            for i in r.values:
                if r.rule_id not in out[i]:
                    out[i].append(r.rule_id)
    return out


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------


def pct(n: float, d: float) -> str:
    return f"{100 * n / d:.1f}" if d else "–"


def md_table(head: list[str], rows: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(lines)


def write(name: str, text: str) -> None:
    """Write analysis/out/<name>.md and print it."""
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.md").write_text(text + "\n")
    print(text)
