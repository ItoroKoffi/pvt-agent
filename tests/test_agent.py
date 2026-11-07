"""The agent loop with a scripted fake LLM: no network, no report data.

The fake plays both roles: with tools it is AGENT_MODEL and returns the
next scripted tool calls; without tools (a page image) it is the
extractor and returns the next scripted JSON reply.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pvt_agent import llm
from pvt_agent.agent.harness import RunConfig, run_agent
from pvt_agent.agent.state import RecordError, WorkingRecord
from pvt_agent.agent.tools import USER_UNAVAILABLE
from pvt_agent.run import resolve_report
from pvt_agent.splits import SplitViolationError, ids_in

REPORT = "FAKE_REPORT"
PAGES = [
    "SUMMARY Bubble point pressure 2500 psig at 200 F Reservoir temperature 200 F",
    "DIFFERENTIAL VAPORIZATION AT 200 F pressure psig solution gas oil ratio relative oil volume",
]


class FakeStore:
    """Two pages of text and one tiny PNG; enough for the tools."""

    def __init__(self, png: Path) -> None:
        self.png = png

    def texts(self, report_id: str) -> list[str]:
        return PAGES

    def text(self, report_id: str, page: int) -> str:
        return PAGES[page - 1]

    def page_count(self, report_id: str) -> int:
        return len(PAGES)

    def image_path(self, report_id: str, page: int) -> Path:
        return self.png


def value(prop, v, unit, tt, page, p=None, basis=None, raw="row"):
    return {"property": prop, "value": v, "unit_as_printed": unit, "test_type": tt,
            "pressure": {"value": p, "unit": "psig"} if p is not None else None,
            "temperature": {"value": 200, "unit": "°F"}, "basis": basis,
            "table_label": PAGES[page - 1][:20], "raw_snippet": raw, "flags": []}


SUMMARY = [value("bubble_point_pressure", 2500, "psig", "CCE", 1),
           value("reservoir_temperature", 200, "°F", "UNKNOWN", 1)]
DL_ROWS = [(2500, 600, 1.35), (2000, 500, 1.31), (1500, 400, 1.27), (1000, 300, 1.23),
           (500, 200, 1.19)]
RESIDUAL = "scf per barrel of residual oil"


def dl_page(shift_at: int | None = None) -> list[dict]:
    out = []
    for p, rs, bo in DL_ROWS:
        rs_read = rs * 10 if p == shift_at else rs  # a decimal-shift misread
        out.append(value("solution_gor", rs_read, "scf/bbl", "DL", 2, p, RESIDUAL))
        out.append(value("oil_fvf", bo, "bbl/bbl", "DL", 2, p, "per barrel of residual oil"))
    return out


class FakeLLM:
    """Scripted replies. `steps` items: a list of (tool, args) calls for one
    agent turn. `pages`: extractor replies, used in order."""

    def __init__(self, steps: list, pages: list[list[dict]] | None = None, cost: float = 0.001):
        self.steps, self.pages, self.cost = list(steps), list(pages or []), cost
        self.agent_calls = self.extractor_calls = 0
        self.seen: list[list[str]] = []  # tool-message contents the agent saw, per call
        self.prompts: list[str] = []  # extractor prompt texts

    def __call__(self, messages, tools=None, model=None, **kw) -> llm.ChatResult:
        if tools:
            self.agent_calls += 1
            self.seen.append([m["content"] for m in messages if m["role"] == "tool"])
            calls = self.steps.pop(0) if self.steps else [("search_report", {"query": "again"})]
            return llm.ChatResult(
                text=None, model="fake-agent", finish_reason="tool_calls", cost=self.cost,
                tool_calls=[llm.ToolCall(f"call{self.agent_calls}_{n}", name, args, json.dumps(args))
                            for n, (name, args) in enumerate(calls)])
        self.extractor_calls += 1
        assert messages[0]["content"][1]["type"] == "image_url"  # the page image is sent
        self.prompts.append(messages[0]["content"][0]["text"])
        return llm.ChatResult(text=json.dumps({"values": self.pages.pop(0)}), tool_calls=[],
                              model="fake-extractor", finish_reason="stop", cost=0.0)


@pytest.fixture
def store(tmp_path: Path) -> FakeStore:
    png = tmp_path / "page.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 16)
    return FakeStore(png)


@pytest.fixture(autouse=True)
def agent_model(monkeypatch) -> None:
    monkeypatch.setenv("AGENT_MODEL", "fake/agent-model")


def run(store, fake, tmp_path, **cfg) -> object:
    return run_agent(REPORT, store, RunConfig(**cfg), chat_fn=fake, runs_dir=tmp_path / "runs",
                     run_id="test", ask_fn=lambda q: "yes, use 2500 psig")


def trace(result) -> list[dict]:
    return [json.loads(line) for line in (result.run_dir / "trace.jsonl").read_text().splitlines()]


# -- runs ------------------------------------------------------------------------------


def test_normal_run_finds_extracts_checks_submits(store, tmp_path) -> None:
    fake = FakeLLM([
        [("search_report", {"query": "bubble point summary"})],
        [("extract_from_page", {"page": 1})],
        [("add_values", {"page": 1, "reason": "summary values"})],
        [("extract_from_page", {"page": 2})],
        [("add_values", {"page": 2, "reason": "DL table"})],
        [("run_checks", {})],
        [("submit", {"notes": "done"})],
    ], pages=[SUMMARY, dl_page()])
    r = run(store, fake, tmp_path)
    assert r.status == "submitted" and r.steps == 7
    assert len(r.record.values) == 2 + 2 * len(DL_ROWS)
    kinds = [e["type"] for e in trace(r)]
    assert kinds[0] == "run_start" and kinds[-1] == "run_end"
    assert kinds.count("extractor_call") == 2 and kinds.count("record_change") == len(r.record.values)
    saved = json.loads((r.run_dir / "summary.json").read_text())
    assert saved["status"] == "submitted" and saved["tool_counts"]["extract_from_page"] == 2


def test_failed_check_leads_to_reread_and_fix(store, tmp_path) -> None:
    # The first reading of the DL page has Rs 3000 for 300 at 1000 psig.
    # After the add, v3..v12 are the DL values; Rs at 1000 psig is v9.
    fake = FakeLLM([
        [("extract_from_page", {"page": 1}), ("add_values", {"page": 1, "reason": "summary"})],
        [("extract_from_page", {"page": 2}), ("add_values", {"page": 2, "reason": "DL table"})],
        [("run_checks", {})],
        [("extract_from_page", {"page": 2, "focus": "flagged as a decimal shift",
                                "target": {"value_id": "v9"}})],
        [("update_value", {"value_id": "v9", "changes": {"value": 300},
                           "reason": "re-read p.2: 300, not 3000 (R7)"})],
        [("run_checks", {})],
        [("submit", {})],
    ], pages=[SUMMARY, dl_page(shift_at=1000), dl_page()])
    r = run(store, fake, tmp_path)
    assert r.status == "submitted" and fake.extractor_calls == 3
    # The targeted reread asked for, and returned, only Rs in the 1000 psig row.
    assert "ONLY solution_gor in the row at pressure 1000" in fake.prompts[2]
    reread = [json.loads(e["result"]) for e in trace(r)
              if e["type"] == "tool_call" and e["name"] == "extract_from_page"][2]
    assert len(reread["candidates"]) == 1 and "solution_gor 300 " in reread["candidates"][0]
    assert reread["outside_target"] == "9 other values left out"
    checks = [json.loads(e["result"]) for e in trace(r)
              if e["type"] == "tool_call" and e["name"] == "run_checks"]
    first, last = checks[0], checks[-1]
    assert first["errors"] > 0 and any("v9" in f["values"] for f in first["findings"])
    assert last["errors"] == 0
    rs = [v.value for v in r.record.values if v.property.value == "solution_gor"]
    assert 3000 not in rs and 300 in rs
    updates = [e["change"] for e in trace(r) if e["type"] == "record_change"
               and e["change"]["action"] == "update"]
    assert updates[0]["reason"].startswith("re-read p.2")


def test_ask_user_in_eval_mode_escalates(store, tmp_path) -> None:
    fake = FakeLLM([
        [("extract_from_page", {"page": 1}), ("add_values", {"page": 1, "reason": "summary"})],
        [("ask_user", {"question": "Is the 2500 psig bubble point gauge or absolute?"})],
        [("update_value", {"value_id": "v1", "changes": {"flags": ["ambiguous_gauge_asked"]},
                           "reason": "user unavailable; recorded the ambiguity"})],
        [("run_checks", {})],
        [("submit", {})],
    ], pages=[SUMMARY])
    r = run(store, fake, tmp_path, mode="eval")
    assert r.status == "submitted" and r.escalations == ["Is the 2500 psig bubble point gauge or absolute?"]
    asked = next(e for e in trace(r) if e["type"] == "tool_call" and e["name"] == "ask_user")
    assert json.loads(asked["result"])["answer"] == USER_UNAVAILABLE
    assert any(e["type"] == "escalation" for e in trace(r))
    assert r.record.values[0].flags == ["ambiguous_gauge_asked"]


def test_ask_user_in_interactive_mode_gets_an_answer(store, tmp_path) -> None:
    fake = FakeLLM([[("ask_user", {"question": "gauge?"})]], cost=0.001)
    r = run(store, fake, tmp_path, mode="interactive", max_steps=1)
    asked = next(e for e in trace(r) if e["type"] == "tool_call" and e["name"] == "ask_user")
    assert json.loads(asked["result"])["answer"] == "yes, use 2500 psig" and r.escalations == []


def test_step_budget_stops_the_run(store, tmp_path) -> None:
    fake = FakeLLM([])  # searches forever
    r = run(store, fake, tmp_path, max_steps=5)
    assert (r.status, r.steps, fake.agent_calls) == ("step_budget", 5, 5)
    assert (r.run_dir / "record.json").exists()
    warned = [e for e in trace(r) if e["type"] == "message" and "steps left" in str(e["message"])]
    assert len(warned) == 1


def test_harness_submits_when_the_budget_runs_out(store, tmp_path) -> None:
    fake = FakeLLM([
        [("extract_from_page", {"page": 2}), ("add_values", {"page": 2, "reason": "DL"})],
    ], pages=[dl_page()])  # then searches until the budget is used up
    r = run(store, fake, tmp_path, max_steps=4)
    summary = json.loads((r.run_dir / "summary.json").read_text())
    assert r.status == "submitted" and summary["submitted"] is True
    assert summary["forced_submit"] is True and summary["forced_submit_result"]["submitted"]
    assert summary["hit_step_budget"] is True and r.steps == 4
    assert [e["type"] for e in trace(r)].count("forced_submit") == 1


def test_a_forced_submit_is_still_checked(store, tmp_path) -> None:
    fake = FakeLLM([
        [("extract_from_page", {"page": 2}), ("add_values", {"page": 2, "reason": "DL"})],
    ], pages=[dl_page(shift_at=1000)])  # Rs 3000: an unflagged R7 error
    r = run(store, fake, tmp_path, max_steps=4)
    summary = json.loads((r.run_dir / "summary.json").read_text())
    assert r.status == "step_budget" and summary["submitted"] is False
    assert summary["forced_submit"] is True and "unresolved" in summary["forced_submit_result"]["error"]


def test_an_own_submit_is_not_forced(store, tmp_path) -> None:
    fake = FakeLLM([
        [("extract_from_page", {"page": 2}), ("add_values", {"page": 2, "reason": "DL"})],
        [("submit", {})],
    ], pages=[dl_page()])
    r = run(store, fake, tmp_path, max_steps=4)
    summary = json.loads((r.run_dir / "summary.json").read_text())
    assert summary["submitted"] is True and summary["forced_submit"] is False


def test_final_steps_message_and_summary(store, tmp_path) -> None:
    r = run(store, FakeLLM([]), tmp_path, max_steps=5)
    warn = next(e["message"]["content"] for e in trace(r) if e["type"] == "message"
                and "steps left" in str(e["message"]))
    assert "Stop extracting" in warn and "run_checks" in warn and "submit" in warn
    assert "not added yet, by page: none" in warn
    summary = json.loads((r.run_dir / "summary.json").read_text())
    assert summary["submitted"] is False and summary["hit_step_budget"] is True
    assert summary["steps"] == summary["max_steps"] == 5


def test_used_tool_results_are_compacted(store, tmp_path) -> None:
    fake = FakeLLM([
        [("extract_from_page", {"page": 2})],                 # step 1: 10 candidates
        [("add_values", {"candidate_ids": ["c1"], "reason": "first row"})],
        [("search_report", {"query": "bubble point"})],       # step 3
        [("add_values", {"page": 2, "reason": "the rest"})],  # step 4
        [("list_values", {})],
    ], pages=[dl_page()])
    run(store, fake, tmp_path, max_steps=5)
    full = fake.seen[1][0]
    assert full.startswith('{"page": 2') and "c10" in full
    # Step 3: 9 candidates still pending, so the extraction is not used yet.
    assert fake.seen[2][0] == full
    # Step 5: all candidates added -> the one-line summary.
    used = fake.seen[4][0]
    assert used == ("[used] extract_from_page p.2: 10 candidates; 10 added (c1->v1, c2->v2, "
                    "c3->v3, c4->v4, c5->v5, c6->v6, c7->v7, c8->v8, c9->v9, c10->v10)")


def test_submit_runs_the_checks_itself(store, tmp_path) -> None:
    fake = FakeLLM([
        [("extract_from_page", {"page": 2}), ("add_values", {"page": 2, "reason": "DL"})],
        [("submit", {})],                               # refused: R7 on v7, no run_checks needed
        [("update_value", {"value_id": "v7", "changes": {"value": 300}, "reason": "re-read"}),
         ("submit", {})],                               # accepted: the fix needs no run_checks
    ], pages=[dl_page(shift_at=1000)])
    r = run(store, fake, tmp_path)
    submits = [json.loads(e["result"]) for e in trace(r)
               if e["type"] == "tool_call" and e["name"] == "submit"]
    assert "unresolved" in submits[0]["error"] and "v7" in str(submits[0]["errors"])
    assert submits[1]["submitted"] is True and r.status == "submitted"


def test_rereads_are_capped_unless_a_check_names_the_value(store, tmp_path) -> None:
    fake = FakeLLM([
        [("extract_from_page", {"page": 2}), ("add_values", {"page": 2, "reason": "DL"})],
        [("extract_from_page", {"page": 2})],                    # reread 1
        [("extract_from_page", {"page": 2})],                    # reread 2
        [("extract_from_page", {"page": 2})],                    # refused
        [("extract_from_page", {"page": 2, "target": {"value_id": "v7"}})],  # refused: not flagged
        [("run_checks", {})],                                     # names v7 (Rs 3000)
        [("extract_from_page", {"page": 2, "target": {"value_id": "v7"}})],  # allowed
    ], pages=[dl_page(shift_at=1000)] * 3 + [dl_page()])
    r = run(store, fake, tmp_path, max_steps=7)
    results = [json.loads(e["result"]) for e in trace(r)
               if e["type"] == "tool_call" and e["name"] == "extract_from_page"]
    assert [("error" in x) for x in results] == [False, False, False, True, True, False]
    assert "reread 2 times" in results[3]["error"]
    assert results[5]["candidates"][0].startswith("c31 solution_gor 300 ")
    assert fake.extractor_calls == 4
    assert json.loads((r.run_dir / "summary.json").read_text())["rereads"] == {"2": 3}


def test_cost_cap_stops_the_run(store, tmp_path) -> None:
    r = run(store, FakeLLM([], cost=0.2), tmp_path, max_cost=0.5)
    assert r.status == "cost_cap" and r.steps == 3


# -- submit rules --------------------------------------------------------------------------


def test_submit_needs_flags_on_remaining_errors(store, tmp_path) -> None:
    flag = ("update_value", {"value_id": "v7", "changes": {"flags": ["unresolved: printed so"]},
                             "reason": "page prints 3000"})
    fake = FakeLLM([
        [("extract_from_page", {"page": 2}), ("add_values", {"page": 2, "reason": "DL"})],
        [("run_checks", {})],
        [("submit", {})],                               # refused: unflagged error
        [flag, ("submit", {})],                         # accepted
    ], pages=[dl_page(shift_at=1000)])
    r = run(store, fake, tmp_path)
    submits = [json.loads(e["result"]) for e in trace(r)
               if e["type"] == "tool_call" and e["name"] == "submit"]
    assert "unresolved" in submits[0]["error"]
    assert submits[1]["submitted"] is True and submits[1]["values"] == 10
    assert r.status == "submitted"
    models = json.loads((r.run_dir / "summary.json").read_text())["models"]
    assert models["agent"] == "fake/agent-model" and models["extractor_used"] == ["fake-extractor"]


def test_bad_tool_calls_return_errors_not_exceptions(store, tmp_path) -> None:
    fake = FakeLLM([[("update_value", {"value_id": "v99", "changes": {"value": 1}, "reason": "x"}),
                     ("no_such_tool", {}), ("read_page_text", {"page": 9})]])
    r = run(store, fake, tmp_path, max_steps=1)
    results = [json.loads(e["result"]) for e in trace(r) if e["type"] == "tool_call"]
    assert all("error" in x for x in results)


# -- the record and the CLI guard ----------------------------------------------------------


def test_record_changes_need_a_reason_and_valid_values() -> None:
    from pvt_agent.validation.synthetic import clean_black_oil_record

    rec = WorkingRecord("R")
    [vid] = rec.add([clean_black_oil_record().values[0]], reason="test")
    with pytest.raises(RecordError):
        rec.update(vid, {"value": 1.0}, reason=" ")
    with pytest.raises(RecordError):
        rec.update(vid, {"test_type": "NOT_A_TEST"}, reason="bad")
    assert rec.version == 1 and rec.log[0].action == "add"


def test_cli_refuses_test_reports() -> None:
    with pytest.raises(SplitViolationError):
        resolve_report(ids_in("test")[0], allow_test=False)
    assert resolve_report("34/10-7", allow_test=False) == "222_34_10_7_PVT_Analysis_Of_Bottom_Hole_Sample"
