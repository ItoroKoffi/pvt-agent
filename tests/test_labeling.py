"""Double-read labeling (pvt_agent.labeling) on synthetic records; no model calls."""

from __future__ import annotations

from pathlib import Path

import pytest

from pvt_agent import labeling as L
from pvt_agent.schema import LabelSource, PVTValue
from pvt_agent.schema import PVTProperty as P
from pvt_agent.schema import TestType as TT  # noqa: N814
from pvt_agent.splits import SplitViolationError
from pvt_agent.validation.synthetic import clean_black_oil_record


@pytest.fixture
def rec():
    return clean_black_oil_record()


def idx(record, prop: P, tt: TT, p: float | None = None) -> int:
    return next(i for i, v in enumerate(record.values) if v.property == prop and v.test_type == tt
                and (p is None or (v.pressure is not None and v.pressure.value == p)))


def changed(record, i: int, **update):
    out = record.model_copy(deep=True)
    out.values[i] = out.values[i].model_copy(update=update)
    return out


def kinds(c: L.Comparison) -> list[str]:
    return [it.kind for it in c.items]


# -- agreement within rounding -------------------------------------------------


@pytest.mark.parametrize("a, b, ok", [
    (1.45, 1.452, True),     # 1.452 rounds to 1.45
    (1.45, 1.46, False),
    (168.4, 168.4, True),
    (168.4, 168.0, True),    # within rounding: 168.4 rounds to 168
    (168.4, 167.0, False),
    (0.9722, 0.9722, True),
    (1.95e-4, 1.95e-4, True),
    (1.95e-4, 1.96e-4, False),
    (None, None, True),
    (None, 1.0, False),
])
def test_values_agree(a, b, ok) -> None:
    assert L.values_agree(a, b) is ok


# -- compare -------------------------------------------------------------------


def test_identical_readers_need_no_review(rec) -> None:
    c = L.compare(rec, rec.model_copy(deep=True))
    assert c.items == [] and len(c.agreed) == len(rec.values)


def test_unit_case_and_dots_are_not_disagreements(rec) -> None:
    i = idx(rec, P.BUBBLE_POINT_PRESSURE, TT.CCE)
    c = L.compare(rec, changed(rec, i, unit_as_printed="P.S.I.G."))
    assert c.items == []


def test_each_kind_of_difference(rec) -> None:
    b = rec.model_copy(deep=True)
    rs = idx(b, P.SOLUTION_GOR, TT.DL, 1000)
    bo = idx(b, P.OIL_FVF, TT.DL, 1000)
    b.values[rs] = b.values[rs].model_copy(update={"value": 380})           # misread digit
    b.values[bo] = b.values[bo].model_copy(update={"unit_as_printed": "rb/STB"})
    dropped = idx(b, P.OIL_VISCOSITY, TT.DL, 500)
    extra = b.values[dropped].model_copy(update={"property": P.GAS_Z_FACTOR, "value": 0.9,
                                                 "unit_as_printed": None})
    del b.values[dropped]
    b.values.append(extra)
    c = L.compare(rec, b)
    assert kinds(c).count("value_disagreement") == 1
    assert kinds(c).count("unit_disagreement") == 1
    assert kinds(c).count("only_a") == 1 and kinds(c).count("only_b") == 1
    # item ids are 1..n in a fixed order, so finalize can find the answers
    assert [it.item_id for it in c.items] == list(range(1, len(c.items) + 1))


def test_agreed_value_failing_a_rule_is_flagged(rec) -> None:
    # Both readers agree on a separator gas gravity of 3.5: R2 range error.
    i = idx(rec, P.GAS_GRAVITY, TT.SEPARATOR)
    a = changed(rec, i, value=3.5)
    c = L.compare(a, a.model_copy(deep=True))
    flags = {it.a: it for it in c.items if it.kind == "rule_flag"}
    # (Correlation rules that use the gas gravity may flag related values too.)
    assert any(r.startswith("R2 error") for r in flags[i].rules)


def test_repeated_rows_pair_by_page_then_value(rec) -> None:
    # Same property, test and pressure on two pages: pairs stay page-aligned.
    i = idx(rec, P.BUBBLE_POINT_PRESSURE, TT.CCE)
    a = rec.model_copy(deep=True)
    v = a.values[i]
    a.values.append(v.model_copy(update={
        "provenance": v.provenance.model_copy(update={"page": 9})}))
    b = a.model_copy(deep=True)
    b.values.reverse()
    c = L.compare(a, b)
    assert c.items == []
    for ia, ib in c.pairs:
        assert a.values[ia].provenance.page == b.values[ib].provenance.page


# -- review sheet and finalize -----------------------------------------------------


def test_review_sheet_round_trip_and_finalize(rec, tmp_path: Path) -> None:
    rs = idx(rec, P.SOLUTION_GOR, TT.DL, 1000)
    b = changed(rec, rs, value=380)
    c = L.compare(rec, b)
    assert kinds(c) == ["value_disagreement"]

    a_file, b_file = tmp_path / "a.json", tmp_path / "b.json"
    rec.save(a_file)
    b.save(b_file)
    sheet = tmp_path / "r.xlsx"
    L.write_review(c, sheet, {"reader_a": a_file, "reader_b": b_file})
    answers, meta = L.read_review(sheet)
    assert meta["reader_a_sha256"] == L.file_sha256(a_file)
    assert answers[1]["correct_value"] is None

    with pytest.raises(L.UnresolvedError, match=r"\[1\]"):
        L.finalize(c, answers, created_by="test")

    answers[1]["correct_value"] = "330"
    final = L.finalize(c, answers, created_by="test")
    assert len(final.values) == len(rec.values)
    adjudicated = [v for v in final.values if v.label_source == LabelSource.ADJUDICATED_BY_ITORO]
    assert [(v.property, v.value) for v in adjudicated] == [(P.SOLUTION_GOR, 330.0)]
    assert all(v.label_source is not None for v in final.values)


def test_settled_rows_get_their_own_sheet_and_are_read_back(rec, tmp_path: Path) -> None:
    from openpyxl import load_workbook

    rs = idx(rec, P.SOLUTION_GOR, TT.DL, 1000)
    bo = idx(rec, P.OIL_FVF, TT.DL, 1000)
    b = changed(changed(rec, rs, value=380), bo, value=9.9)
    c = L.compare(rec, b)
    first, second = (it.item_id for it in c.items)
    sheet = tmp_path / "r.xlsx"
    rec.save(tmp_path / "a.json")
    L.write_review(c, sheet, {"reader_a": tmp_path / "a.json"},
                   {second: L.Prefill("a", "resolved by convention: x")})
    wb = load_workbook(sheet)
    assert [r[0] for r in wb["review"].iter_rows(min_row=2, values_only=True)] == [first]
    assert [r[0] for r in wb[L.SETTLED_SHEET].iter_rows(min_row=2, values_only=True)] == [second]
    answers, _ = L.read_review(sheet)
    assert answers[first]["correct_value"] is None and answers[second]["correct_value"] == "a"


def test_finalize_keep_drop_and_rule_flag_blank(rec) -> None:
    i = idx(rec, P.GAS_GRAVITY, TT.SEPARATOR)
    a = changed(rec, i, value=3.5)  # agreed but fails R2 -> rule_flag
    b = a.model_copy(deep=True)
    extra = idx(b, P.OIL_VISCOSITY, TT.DL, 500)
    del b.values[extra]              # -> only_a
    c = L.compare(a, b)
    by_kind = {it.kind: it.item_id for it in c.items}
    final = L.finalize(c, {by_kind["rule_flag"]: {"correct_value": None},
                           by_kind["only_a"]: {"correct_value": "drop"}}, created_by="t")
    assert len(final.values) == len(a.values) - 1
    kept = next(v for v in final.values if v.property == P.GAS_GRAVITY and v.test_type == TT.SEPARATOR)
    assert kept.value == 3.5 and kept.label_source == LabelSource.DOUBLE_READ_AGREED


def test_more_precise_reading_wins_on_agreement(rec) -> None:
    i = idx(rec, P.OIL_FVF, TT.SEPARATOR)
    a = changed(rec, i, value=1.32)
    b = changed(rec, i, value=1.324)
    final = L.finalize(L.compare(a, b), {}, created_by="t")
    assert next(v.value for v in final.values
                if v.property == P.OIL_FVF and v.test_type == TT.SEPARATOR) == 1.324


# -- Reader B replies ------------------------------------------------------------


def test_parse_reader_b_reply_sets_provenance_and_rejects_bad_items() -> None:
    reply = """```json
{"values": [
  {"property": "bubble_point_pressure", "value": 790, "unit_as_printed": "PSIG",
   "test_type": "CCE", "pressure": null, "temperature": {"value": 149, "unit": "°F"},
   "basis": null, "sample_id": null, "table_label": "VOLUMETRIC DATA",
   "raw_snippet": "790 PSIG at 149°F", "flags": []},
  {"property": "bubble_point", "value": 1, "test_type": "CCE"},
  {"property": "oil_fvf", "value": null, "test_type": "UNKNOWN", "flags": []}
]}
```"""
    values, rejects = L.parse_reader_b_reply(reply, "R1", 7)
    assert len(values) == 1 and len(rejects) == 2
    v: PVTValue = values[0]
    assert (v.provenance.file, v.provenance.page, v.provenance.extraction_method) == ("R1.pdf", 7, "vision")
    assert "illegible" in rejects[1].error  # null value without the flag


def test_pipeline_refuses_test_reports() -> None:
    from pvt_agent.splits import ids_in

    with pytest.raises(SplitViolationError):
        L.resolve_dev_report(ids_in("test")[0])
    with pytest.raises(SplitViolationError):
        L.resolve_label_report(ids_in("test")[0])  # no --test
    assert L.resolve_dev_report("6407/9-1") == "133_07_Reservoir_fluid_study_1"


def test_test_labeling_needs_the_freeze(monkeypatch) -> None:
    from pvt_agent.splits import ids_in

    test_id = ids_in("test")[0]
    monkeypatch.setattr(L, "check_frozen", lambda: None)
    assert L.resolve_label_report(test_id, allow_test=True) == test_id

    def not_frozen() -> None:
        raise SplitViolationError("not frozen")

    monkeypatch.setattr(L, "check_frozen", not_frozen)
    with pytest.raises(SplitViolationError):
        L.resolve_label_report(test_id, allow_test=True)
    assert L.resolve_label_report("6407/9-1", allow_test=True)  # dev needs no freeze


def test_same_number_with_other_conditions_is_one_item(rec) -> None:
    # Reader B attaches a pressure to a summary value that Reader A left without one.
    i = idx(rec, P.BUBBLE_POINT_PRESSURE, TT.CCE)
    b = changed(rec, i, test_type=TT.UNKNOWN)
    c = L.compare(rec, b)
    assert kinds(c) == ["condition_disagreement"]
    final = L.finalize(c, {1: {"correct_value": "b"}}, created_by="t")
    v = next(v for v in final.values if v.property == P.BUBBLE_POINT_PRESSURE)
    assert v.test_type == TT.UNKNOWN and v.label_source == LabelSource.ADJUDICATED_BY_ITORO


def test_unit_answer_a_or_b_picks_that_readers_unit(rec) -> None:
    i = idx(rec, P.OIL_FVF, TT.SEPARATOR)
    c = L.compare(rec, changed(rec, i, unit_as_printed="bbl/STB"))
    final = L.finalize(c, {1: {"correct_value": "b"}}, created_by="t")
    assert next(v.unit_as_printed for v in final.values
                if v.property == P.OIL_FVF and v.test_type == TT.SEPARATOR) == "bbl/STB"


# -- answer syntax: field changes and merge ------------------------------------------


@pytest.mark.parametrize("raw, base, changes, page", [
    ("air=1", "air=1", {}, None),                    # a unit, not a field change
    ("b; temperature=60 °F", "b", {"temperature": "60 °F"}, None),
    ("a; unit=m3/Sm3 STO", "a", {"unit": "m3/Sm3 STO"}, None),
    ("merge p.8", "merge", {}, 8),
    ("keep; pressure=none", "keep", {"pressure": ""}, None),
    (330, 330.0, {}, None),
    ("keep; basis+=computed (flash program)", "keep", {"basis+": "computed (flash program)"}, None),
    ("a; test_type=DST", "a", {"test_type": "DST"}, None),
])
def test_parse_answer(raw, base, changes, page) -> None:
    ans = L.parse_answer(raw)
    assert (ans.base, ans.changes, ans.merge_page) == (base, changes, page)


def test_basis_append_and_test_type_change(rec) -> None:
    v = rec.values[0].model_copy(update={"basis": "first stage; (1) per bbl"})
    out = L.apply_changes(v, {"basis+": "computed", "test_type": "dst"})
    assert out.basis == "first stage; (1) per bbl; computed" and out.test_type is TT.DST
    assert L.apply_changes(v.model_copy(update={"basis": None}), {"basis+": "x"}).basis == "x"


def test_parse_answer_rejects_unknown_change() -> None:
    with pytest.raises(ValueError):
        L.parse_answer("a; colour=red")


def test_finalize_applies_field_changes(rec) -> None:
    i = idx(rec, P.STOCK_TANK_API_OR_DENSITY, TT.SEPARATOR)
    c = L.compare(rec, changed(rec, i, unit_as_printed="°API @ 60°F."))
    final = L.finalize(c, {1: {"correct_value": "a; temperature=60 °F"}}, created_by="t")
    v = next(v for v in final.values if v.property == P.STOCK_TANK_API_OR_DENSITY)
    assert (v.unit_as_printed, v.temperature.value, v.temperature.unit) == ("°API", 60.0, "°F")
    assert v.label_source == LabelSource.ADJUDICATED_BY_ITORO


def test_finalize_merge_adds_page_to_labeled_value(rec) -> None:
    i = idx(rec, P.BUBBLE_POINT_PRESSURE, TT.CCE)
    b = rec.model_copy(deep=True)
    pb = b.values[i]
    b.values.append(pb.model_copy(update={
        "test_type": TT.SEPARATOR,
        "provenance": pb.provenance.model_copy(update={"page": 4, "raw_snippet": "(3) ... at 2500 psig"})}))
    c = L.compare(rec, b)
    assert kinds(c) == ["only_b"]
    final = L.finalize(c, {1: {"correct_value": f"merge p.{pb.provenance.page}"}}, created_by="t")
    pbs = [v for v in final.values if v.property == P.BUBBLE_POINT_PRESSURE]
    assert len(pbs) == 1 and pbs[0].provenance.also_on_pages == [4]
    with pytest.raises(L.UnresolvedError, match="merge p.9"):
        L.finalize(c, {1: {"correct_value": "merge p.9"}}, created_by="t")


def test_same_page_reading_beats_cross_page_pair(rec) -> None:
    # A labels a value on page 1 as UNKNOWN. B labels it on page 1 as DST and
    # also takes the same number, as UNKNOWN, from page 3. A's value must
    # pair with B's page-1 reading (as a condition row), not the page-3 one.
    i = idx(rec, P.RESERVOIR_TEMPERATURE, TT.UNKNOWN)
    b = changed(rec, i, test_type=TT.DST)
    v = rec.values[i]
    b.values.append(v.model_copy(update={
        "provenance": v.provenance.model_copy(update={"page": 3})}))
    c = L.compare(rec, b)
    assert sorted(kinds(c)) == ["condition_disagreement", "only_b"]
    cond = next(it for it in c.items if it.kind == "condition_disagreement")
    assert c.b.values[cond.b].provenance.page == v.provenance.page


def test_condition_row_can_merge_into_another_page(rec) -> None:
    # The same Pb on a summary page, read as CCE by A and UNKNOWN by B, is
    # the CCE table's value: merge it there.
    i = idx(rec, P.BUBBLE_POINT_PRESSURE, TT.CCE)
    pb = rec.values[i]
    a = rec.model_copy(deep=True)
    a.values.append(pb.model_copy(update={"provenance": pb.provenance.model_copy(update={"page": 7})}))
    b = a.model_copy(deep=True)
    b.values[-1] = b.values[-1].model_copy(update={"test_type": TT.UNKNOWN})
    c = L.compare(a, b)
    assert kinds(c) == ["condition_disagreement"]
    final = L.finalize(c, {1: {"correct_value": f"merge p.{pb.provenance.page}"}}, created_by="t")
    pbs = [v for v in final.values if v.property == P.BUBBLE_POINT_PRESSURE]
    assert len(pbs) == 1 and pbs[0].provenance.also_on_pages == [7]


def test_a_label_question_goes_to_itoro_and_not_into_the_label(rec) -> None:
    q = "label_question: field separator gas: is this gas_gravity?"
    a, b = changed(rec, 0, flags=[q]), rec.model_copy(deep=True)
    c = L.compare(a, b)
    rows = [it for it in c.items if it.questions]
    assert [it.kind for it in rows] == ["label_question"]
    assert rows[0].questions == ["field separator gas: is this gas_gravity?"]
    assert L.item_row(c, rows[0])["question"].startswith("field separator gas")
    with pytest.raises(L.UnresolvedError):
        L.finalize(c, {}, "test")  # a question needs an answer
    out = L.finalize(c, {rows[0].item_id: {L.ANSWER_COL: "keep"}}, "test")
    kept = [v for v in out.values if v.value == a.values[0].value
            and v.property == a.values[0].property]
    assert kept and all(not v.flags for v in kept)
    assert kept[0].label_source == LabelSource.ADJUDICATED_BY_ITORO
    pre = {rows[0].item_id: L.Prefill("keep", "resolved by convention: x")}
    assert L.without_questions(c, pre) == {}
