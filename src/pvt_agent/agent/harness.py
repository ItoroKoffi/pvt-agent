"""
The agent loop: a plain tool-calling loop over pvt_agent.llm.chat.

    messages = [system, task]
    repeat:
        reply = chat(messages, tools)          # one step
        run each tool call, append its result
    until submit is accepted, the step budget is used up, or the cost cap
    is reached.

No framework: every message, tool call, result and record change is
written to runs/<run_id>/trace.jsonl, so a run can be replayed and read
line by line. The run also saves record.json (the working record as an
ExtractionRecord, submitted or not), summary.json and replies.jsonl (every
raw reply of the agent model and the extractor, via llm.set_reply_log).

Forced submit. If the step budget runs out before an accepted submit, the
harness calls submit itself once; summary.json records forced_submit and
its result, and the run counts as submitted only if that submit is
accepted (it runs the same checks as the agent's own).

Budgets. A step is one AGENT_MODEL call. The cost cap covers the agent's
calls and the extractor calls made by extract_from_page; it is checked
before each step, so a run can overshoot it by at most one step. With
WARN_STEPS_LEFT steps to go, the model is told to stop extracting, check,
flag and submit, batching the calls (dev run 34/10-7: check, flag, check,
submit took four steps and the run ended before submit).

Compaction. Once the model has acted on a tool result (Toolbox.is_used),
it is replaced before the next call by Toolbox.summarize(...), a one-line
summary. Short results (under COMPACT_MIN_CHARS) are kept. The full result
stays in the trace. Dev run 34/10-7 without this: 753k prompt tokens over
30 steps, most of them old page transcriptions.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pvt_agent import llm
from pvt_agent.agent.prompts import MODE_NOTES, SYSTEM_PROMPT, TASK_PROMPT
from pvt_agent.agent.state import WorkingRecord
from pvt_agent.agent.tools import TOOL_SPECS, Mode, Toolbox
from pvt_agent.paths import RUNS_DIR
from pvt_agent.schema import ExtractionRecord

DEFAULT_MAX_STEPS = 40  # agent v2 (v1: 30; both v1 error-injection runs used all 30)
DEFAULT_MAX_COST = 0.50  # USD per run
WARN_STEPS_LEFT = 3
COMPACT_MIN_CHARS = 400  # tool results shorter than this are never summarised
FINAL_STEPS_MESSAGE = (
    "{left} steps left. Stop extracting. Candidates not added yet, by page: {pending}; they "
    "are lost unless added. In your next reply: add_values for the ones to keep, then "
    "run_checks. In the reply after it: update_value to add 'unresolved: <why>' flags to any "
    "remaining errors, skip_page (with the reason, e.g. 'out of steps') for each table page "
    "still to do: {todo}, then submit, all in that one reply (tool calls in one reply run in "
    "order; submit runs the checks itself).")
TRACE_TEXT_LIMIT = 20000  # characters of one tool result kept in the trace


@dataclass
class RunConfig:
    """Settings for one run."""

    mode: Mode = "eval"
    max_steps: int = DEFAULT_MAX_STEPS
    max_cost: float = DEFAULT_MAX_COST
    model: str | None = None  # AGENT_MODEL when None


@dataclass
class RunResult:
    """What run_agent returns."""

    run_id: str
    status: str  # "submitted" (by the agent, or forced at the budget) | "step_budget" | "cost_cap"
    steps: int
    cost: float  # USD: agent + extractor
    record: ExtractionRecord
    run_dir: Path
    escalations: list[str] = field(default_factory=list)
    tool_counts: dict[str, int] = field(default_factory=dict)


class Trace:
    """Append-only JSONL trace of one run."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")

    def write(self, kind: str, **payload: Any) -> None:
        entry = {"t": datetime.now(timezone.utc).isoformat(), "type": kind, **payload}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, default=str) + "\n")


def run_agent(
    report_id: str,
    store: Any,
    config: RunConfig | None = None,
    *,
    wellbore: str | None = None,
    document_name: str | None = None,
    chat_fn: Callable[..., llm.ChatResult] = llm.chat,
    ask_fn: Callable[[str], str] = input,
    runs_dir: Path = RUNS_DIR,
    run_id: str | None = None,
    toolbox_factory: Callable[..., Toolbox] = Toolbox,
) -> RunResult:
    """Run the agent on one report and return the result.

    Args:
        report_id: a report the store will serve (the PageStore applies the
            split rule; the CLI checks it too).
        store: PageStore (or a test double with the same methods).
        config: mode, step budget, cost cap, agent model.
        wellbore, document_name: shown to the model and copied to the record.
        chat_fn: llm.chat, or a scripted fake for tests (agent and extractor).
        ask_fn: how ask_user reaches a person in interactive mode.
        runs_dir, run_id: where the trace goes (runs/<run_id>/).
        toolbox_factory: builds the Toolbox (same arguments); the error-
            injection evaluation (eval.perturb_eval) passes one that
            corrupts extractions. The agent's prompts and loop are the same.
    """
    cfg = config or RunConfig()
    run_id = run_id or f"agent-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"
    run_dir = runs_dir / run_id
    trace = Trace(run_dir / "trace.jsonl")
    llm.set_run_id(run_id)
    llm.set_reply_log(run_dir / "replies.jsonl")  # logging only: every raw model reply

    record = WorkingRecord(report_id, wellbore, document_name)
    tools = toolbox_factory(report_id, store, record, cfg.mode, chat_fn=chat_fn, ask_fn=ask_fn,
                            on_event=lambda kind, payload: trace.write(kind, **payload))
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": TASK_PROMPT.format(
            report_id=report_id, wellbore=wellbore or "?", document_name=document_name or "?",
            n_pages=store.page_count(report_id), mode=cfg.mode, mode_note=MODE_NOTES[cfg.mode],
            max_steps=cfg.max_steps)},
    ]
    trace.write("run_start", run_id=run_id, report_id=report_id, mode=cfg.mode,
                max_steps=cfg.max_steps, max_cost=cfg.max_cost, final_mode=llm.is_final_mode())
    for m in messages:
        trace.write("message", step=0, message=m)

    agent_cost, steps, status = 0.0, 0, "step_budget"
    tool_counts: dict[str, int] = {}
    # Tool results not yet summarised: (step, message, tool name, args, result).
    unused: list[tuple[int, dict[str, Any], str, dict[str, Any] | None, dict[str, Any]]] = []
    compacted_chars = 0
    while steps < cfg.max_steps:
        if agent_cost + tools.cost >= cfg.max_cost:
            status = "cost_cap"
            break
        steps += 1
        tools.step = steps
        # Summarise the results the model has acted on (see Toolbox.is_used).
        for item in [u for u in unused if tools.is_used(u[2], u[3], u[4], u[0])]:
            unused.remove(item)
            at, tool_msg, name, args, result = item
            summary = tools.summarize(name, args, result)
            compacted_chars += len(tool_msg["content"]) - len(summary)
            tool_msg["content"] = summary
            trace.write("compacted", step=steps, result_of_step=at, name=name, summary=summary)
        reply = chat_fn(messages, tools=TOOL_SPECS, model=cfg.model)
        agent_cost += reply.cost or 0.0
        msg = reply.assistant_message()
        messages.append(msg)
        trace.write("llm_call", step=steps, model=reply.model, finish_reason=reply.finish_reason,
                    prompt_tokens=reply.prompt_tokens, completion_tokens=reply.completion_tokens,
                    cost=reply.cost, total_cost=agent_cost + tools.cost)
        trace.write("message", step=steps, message=msg)

        if not reply.tool_calls:
            # A text-only reply ends nothing: remind the model how to finish.
            nudge = {"role": "user", "content": "Use the tools. When the record is complete, "
                     "run_checks and then submit."}
            messages.append(nudge)
            trace.write("message", step=steps, message=nudge)
            continue

        for call in reply.tool_calls:
            tool_counts[call.name] = tool_counts.get(call.name, 0) + 1
            n_changes = len(record.log)
            result = tools.call(call.name, call.arguments)
            content = json.dumps(result, default=str)
            trace.write("tool_call", step=steps, id=call.id, name=call.name,
                        arguments=call.arguments, raw_arguments=None if call.arguments is not None
                        else call.raw_arguments, result=content[:TRACE_TEXT_LIMIT])
            for change in record.log[n_changes:]:
                trace.write("record_change", step=steps, change=asdict(change))
            tool_msg = {"role": "tool", "tool_call_id": call.id, "content": content}
            messages.append(tool_msg)
            if len(content) >= COMPACT_MIN_CHARS:
                unused.append((steps, tool_msg, call.name, call.arguments, result))
        if tools.submitted:
            status = "submitted"
            break
        left = cfg.max_steps - steps
        if left == WARN_STEPS_LEFT:
            warn = {"role": "user", "content": FINAL_STEPS_MESSAGE.format(
                left=left, todo=tools.todo_pages() or "none",
                pending=tools.pending_by_page() or "none")}
            messages.append(warn)
            trace.write("message", step=steps, message=warn)

    # The step budget ran out before the agent's own submit was accepted:
    # submit on its behalf. submit runs the checks itself, so this succeeds
    # only if the record would have been accepted anyway (no unflagged
    # errors, every table page handled); summary.json says it was forced.
    # (Confirmation run 34/10-7: the agent never called submit in its last
    # three steps.)
    forced: dict[str, Any] | None = None
    if status == "step_budget":
        forced = tools.call("submit", {"notes": "forced by the harness at the step budget"})
        trace.write("forced_submit", step=steps, result=forced)
        if tools.submitted:
            status = "submitted"

    total = agent_cost + tools.cost
    final = record.to_record(created_by=f"pvt-agent ({cfg.model or llm.env('AGENT_MODEL')})",
                             notes=f"run {run_id}, status {status}"
                                   + (f"; agent notes: {tools.notes}" if tools.notes else ""))
    final.save(run_dir / "record.json")
    summary = {"run_id": run_id, "report_id": report_id, "status": status,
               "submitted": status == "submitted",
               "hit_step_budget": steps >= cfg.max_steps and forced is not None,
               "forced_submit": forced is not None,
               "forced_submit_result": forced,
               "steps": steps, "max_steps": cfg.max_steps,
               "cost_usd": round(total, 6), "agent_cost_usd": round(agent_cost, 6),
               "extractor_cost_usd": round(tools.cost, 6), "values": len(record),
               "record_changes": len(record.log), "tool_counts": tool_counts,
               "rereads": {p: n - 1 for p, n in sorted(tools.extractions.items()) if n > 1},
               "pages_extracted": sorted(tools.extractions), "pages_skipped": tools.skipped,
               "table_pages_todo": tools.todo_pages(),
               "compacted_chars": compacted_chars,
               "escalations": tools.escalations,
               # Exact model ids: what .env asked for and what the replies named.
               "models": {"agent": cfg.model or llm.env("AGENT_MODEL"),
                          "extractor_configured": llm.extractor_model(),
                          "extractor_used": sorted(tools.extractor_models),
                          "final_mode": llm.is_final_mode()}}
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2))
    trace.write("run_end", **summary)
    llm.set_reply_log(None)
    return RunResult(run_id, status, steps, total, final, run_dir, tools.escalations, tool_counts)
