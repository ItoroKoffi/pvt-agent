"""Error-injection evaluation with the scripted fakes of test_agent: no network, no report data."""

from __future__ import annotations

import json
import random

from test_agent import REPORT, FakeLLM, dl_page, run, store, value  # noqa: F401 (store is a fixture)

from pvt_agent.agent.state import WorkingRecord
from pvt_agent.eval import perturb_eval as pe
from pvt_agent.labeling import parse_reader_b_reply
from pvt_agent.schema import ExtractionRecord, PVTValue
from pvt_agent.schema import TestType as TT  # noqa: N814
from pvt_agent.validation import perturb


def values(items: list[dict], page: int = 2) -> list[PVTValue]:
    return parse_reader_b_reply(json.dumps({"values": items}), REPORT, page)[0]


def gold_of(items: list[dict]) -> ExtractionRecord:
    return ExtractionRecord(report_id=REPORT, created_by="test", values=values(items))


def toolbox(store, fake, share: float, recovery: bool = True) -> pe.CorruptingToolbox:
    return pe.CorruptingToolbox(REPORT, store, WorkingRecord(REPORT), chat_fn=fake,
                                corruptor=pe.Corruptor(seed=1, share=share), recovery=recovery)


# -- corruptors ----------------------------------------------------------------------


def test_each_value_corruptor_changes_one_thing() -> None:
    rs, bo = values(dl_page()[:2])  # DL Rs 600 scf/bbl and Bo 1.35 bbl/bbl at 2500 psig
    rng = random.Random(0)
    shifted, _ = perturb.corrupt_decimal_shift(rs, rng, [rs, bo])
    assert shifted.value in (6000, 60)
    swapped, text = perturb.corrupt_digit_swap(bo, rng, [rs, bo])
    assert swapped.value in (3.15, 1.53) and "->" in text
    assert perturb.corrupt_digit_swap(rs.model_copy(update={"value": 600.0}), rng, []) is None
    unit, _ = perturb.corrupt_unit_swap(rs, rng, [rs, bo])
    assert unit.unit_as_printed == "bbl/bbl"
    gauge, _ = perturb.corrupt_gauge_absolute_mixup(rs, rng, [])
    assert gauge.pressure.unit == "psia" and gauge.unit_as_printed == rs.unit_as_printed
    basis, _ = perturb.corrupt_dl_corrected_mixup(rs, rng, [])
    assert basis.test_type == TT.CORRECTED_TO_SEPARATOR
    assert rs.value == 600 and rs.test_type == TT.DL  # the input is never changed


def test_the_same_value_is_corrupted_the_same_way_every_time() -> None:
    page = values(dl_page())
    a, b = pe.Corruptor(seed=3, share=0.5), pe.Corruptor(seed=3, share=0.5)
    first = [a.maybe_corrupt(v, page) for v in page]
    second = [b.maybe_corrupt(v, page) for v in reversed(page)][::-1]
    assert [c and (c.type, c.corrupted) for c in first] == [c and (c.type, c.corrupted) for c in second]
    assert pe.Corruptor(share=0.0).maybe_corrupt(page[0], page) is None
    assert pe.Corruptor(share=1.0).maybe_corrupt(page[0], page) is not None


# -- the agent's toolbox ---------------------------------------------------------------


def test_only_the_first_reading_of_a_page_is_corrupted(store) -> None:
    tools = toolbox(store, FakeLLM([], pages=[dl_page(), dl_page()]), share=1.0)
    first = tools.call("extract_from_page", {"page": 2})
    true_lines = [line.split(" ", 1)[1] for line in
                  toolbox(store, FakeLLM([], pages=[dl_page()]), 0.0)
                  .call("extract_from_page", {"page": 2})["candidates"]]
    assert len(tools.corruptor.done) == 10
    assert all(line.split(" ", 1)[1] not in true_lines for line in first["candidates"])
    again = tools.call("extract_from_page", {"page": 2, "target": {"property": "oil_fvf"}})
    assert all(line.split(" ", 1)[1] in true_lines for line in again["candidates"])
    assert len(tools.corruptor.done) == 10  # the reread added none


def test_without_recovery_rereads_and_fixes_of_named_values_are_refused(store) -> None:
    tools = toolbox(store, FakeLLM([], pages=[dl_page()]), share=0.0, recovery=False)
    tools.call("extract_from_page", {"page": 2})
    tools.call("add_values", {"page": 2, "reason": "DL"})
    assert "disabled" in tools.call("extract_from_page", {"page": 2})["error"]
    tools.ever_flagged["v1"].append("R7")  # as if a check had named v1
    assert "error" in tools.call("update_value", {"value_id": "v1", "changes": {"value": 60},
                                                  "reason": "fix"})
    assert "error" in tools.call("remove_value", {"value_id": "v1", "reason": "drop"})
    ok = tools.call("update_value", {"value_id": "v1", "changes": {"flags": ["unresolved: x"]},
                                     "reason": "flag"})
    assert "updated" in ok
    assert "updated" in tools.call("update_value", {"value_id": "v2", "changes": {"value": 1.4},
                                                    "reason": "not named"})


def test_detection_and_recovery_are_scored(store) -> None:
    tools = toolbox(store, FakeLLM([], pages=[dl_page(), dl_page()]), share=1.0)
    tools.call("extract_from_page", {"page": 2})
    tools.call("add_values", {"page": 2, "reason": "DL"})
    tools.call("run_checks", {})
    # Look again, drop the first reading and keep the second (true) one.
    tools.call("extract_from_page", {"page": 2})
    for vid in list(tools.record.ids()):
        tools.call("remove_value", {"value_id": vid, "reason": "reread"})
    tools.call("add_values", {"page": 2, "reason": "reread"})
    final = tools.record.to_record(created_by="test")
    m = pe.agent_metrics(tools, final, gold_of(dl_page()))
    totals = {k: sum(t[k] for t in m["by_type"].values()) for k in ("n", "added", "scorable", "recovered")}
    assert totals == {"n": 10, "added": 10, "scorable": 10, "recovered": 10}
    assert m["clean_values_added"] == 10 and m["false_fix"]["false_fixes"] == 0
    assert any(t["detected"] for t in m["by_type"].values())  # some check named a corrupted value


def test_a_correct_value_changed_to_a_wrong_one_is_a_false_fix(store) -> None:
    tools = toolbox(store, FakeLLM([], pages=[dl_page()]), share=0.0)
    tools.call("extract_from_page", {"page": 2})
    tools.call("add_values", {"page": 2, "reason": "DL"})
    tools.call("update_value", {"value_id": "v1", "changes": {"value": 6000}, "reason": "oops"})
    m = pe.agent_metrics(tools, tools.record.to_record(created_by="test"), gold_of(dl_page()))
    assert m["false_fix"] == {"correct_at_add": 10, "changed": 1, "false_fixes": 1,
                              "rate": 0.1, "values": ["v1"]}


def test_the_harness_logs_each_corruption(store, tmp_path) -> None:
    holder = {}

    def factory(*a, **kw):
        holder["t"] = pe.CorruptingToolbox(*a, corruptor=pe.Corruptor(share=1.0), **kw)
        return holder["t"]

    from pvt_agent.agent.harness import RunConfig, run_agent
    fake = FakeLLM([[("extract_from_page", {"page": 2})],
                    [("add_values", {"page": 2, "reason": "DL"})]], pages=[dl_page()])
    r = run_agent(REPORT, store, RunConfig(max_steps=2), chat_fn=fake, runs_dir=tmp_path,
                  run_id="p", toolbox_factory=factory)
    events = [json.loads(x) for x in (r.run_dir / "trace.jsonl").read_text().splitlines()]
    logged = [e for e in events if e["type"] == "corruption"]
    assert len(logged) == 10 and {"corruption_type", "page", "original", "corrupted"} <= set(logged[0])


# -- baselines -------------------------------------------------------------------------


class _Store:
    def text(self, report_id: str, page: int) -> str:
        return "600 1.35 500 1.31"


def test_baseline_records_get_the_same_corruption_and_one_check() -> None:
    items = dl_page()
    record = gold_of(items)
    unpaged = values([value("reservoir_temperature", 200, "°F", "UNKNOWN", 1)], 1)[0]
    unpaged.provenance.page = None
    record.values.append(unpaged)
    corrupted, m = pe.baseline_metrics(record, pe.Corruptor(share=1.0), _Store(), REPORT)
    assert sum(t["n"] for t in m["by_type"].values()) == 10  # the value without a page is left alone
    assert corrupted.values[-1] == unpaged and record.values[0].value == 600
    agent_side = pe.Corruptor(share=1.0)
    page = values(items)
    assert [agent_side.maybe_corrupt(v, page).corrupted for v in page] == \
        [v.model_dump(mode="json") for v in corrupted.values[:10]]


def test_every_table_states_the_realised_share() -> None:
    m = {"by_type": {}, "clean_values_added": 0, "clean_values_named_by_checks": 0}
    text = pe.table(m, {"corrupted": 3, "values_offered": 20, "realised_share": 0.15,
                        "share": 0.1, "seed": 7})
    assert text.splitlines()[0].startswith("corrupted 3 of 20 values offered: realised share 15.0%")
