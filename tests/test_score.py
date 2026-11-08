"""pvt_agent.eval.score on synthetic records (no report data)."""

from __future__ import annotations

import pytest

from pvt_agent.eval.score import score, value_matches
from pvt_agent.schema import PVTProperty as P
from pvt_agent.schema import Quantity
from pvt_agent.schema import TestType as TT  # noqa: N814
from pvt_agent.validation.synthetic import clean_black_oil_record


@pytest.fixture
def gold():
    return clean_black_oil_record()


def idx(record, prop: P, tt: TT, p: float | None = None) -> int:
    return next(i for i, v in enumerate(record.values) if v.property == prop and v.test_type == tt
                and (p is None or (v.pressure is not None and v.pressure.value == p)))


def changed(record, i: int, **update):
    out = record.model_copy(deep=True)
    out.values[i] = out.values[i].model_copy(update=update)
    return out


def test_perfect_prediction_scores_one(gold) -> None:
    s = score(gold.model_copy(deep=True), gold).overall
    assert (s.value_accuracy, s.unit_accuracy, s.completeness, s.precision,
            s.provenance_accuracy, s.correct_recall) == (1, 1, 1, 1, 1, 1)


def test_wrong_value_counts_against_value_accuracy_only(gold) -> None:
    i = idx(gold, P.SOLUTION_GOR, TT.DL, 1000)
    s = score(changed(gold, i, value=380.0), gold)
    assert s.overall.completeness == 1 and s.overall.value_ok == len(gold.values) - 1
    assert s.by_property["solution_gor"].value_ok == s.by_property["solution_gor"].matched - 1


def test_value_compared_after_unit_conversion(gold) -> None:
    # 2500 psig printed as 172.37 barg: same value, different unit text.
    i = idx(gold, P.BUBBLE_POINT_PRESSURE, TT.CCE)
    pred = changed(gold, i, value=172.37, unit_as_printed="barg")
    pr = next(p for p in score(pred, gold).pairs if p.gold == i)
    assert pr.value_ok and not pr.unit_ok


def test_pressure_condition_matched_in_psia(gold) -> None:
    i = idx(gold, P.SOLUTION_GOR, TT.DL, 1000)
    pred = changed(gold, i, pressure=Quantity(value=68.95, unit="barg"))
    assert any(p.gold == i and p.pred == i for p in score(pred, gold).pairs)


def test_tolerance_is_relative(gold) -> None:
    g = gold.values[idx(gold, P.OIL_FVF, TT.DL, 1000)]
    assert value_matches(g, g.model_copy(update={"value": g.value * 1.004}))
    assert not value_matches(g, g.model_copy(update={"value": g.value * 1.01}))


def test_missing_and_extra_values(gold) -> None:
    i = idx(gold, P.OIL_VISCOSITY, TT.DL, 500)
    pred = gold.model_copy(deep=True)
    del pred.values[i]
    pred.values.append(pred.values[0].model_copy(update={"property": P.GAS_Z_FACTOR,
                                                         "unit_as_printed": None, "value": 0.9}))
    s = score(pred, gold)
    assert s.missed == [i] and len(s.extra) == 1
    assert s.overall.completeness == pytest.approx((len(gold.values) - 1) / len(gold.values))
    assert s.by_property["gas_z_factor"].precision == 0


def test_test_type_matters_except_for_reservoir_conditions(gold) -> None:
    i = idx(gold, P.RESERVOIR_TEMPERATURE, TT.UNKNOWN)
    assert score(changed(gold, i, test_type=TT.DST), gold).missed == []
    j = idx(gold, P.BUBBLE_POINT_PRESSURE, TT.CCE)
    assert score(changed(gold, j, test_type=TT.DL), gold).missed == [j]


def test_page_counts_if_in_also_on_pages(gold) -> None:
    i = idx(gold, P.BUBBLE_POINT_PRESSURE, TT.CCE)
    v = gold.values[i]
    g = changed(gold, i, provenance=v.provenance.model_copy(update={"also_on_pages": [9]}))
    pred = changed(gold, i, provenance=v.provenance.model_copy(update={"page": 9}))
    assert next(p for p in score(pred, g).pairs if p.gold == i).page_ok
    assert not next(p for p in score(pred, gold).pairs if p.gold == i).page_ok


def test_different_reports_refused(gold) -> None:
    with pytest.raises(ValueError):
        score(gold.model_copy(update={"report_id": "other"}), gold)


def test_unit_typography_ignored(gold) -> None:
    # Superscripts, case, spaces and a trailing period are typography, not units.
    i = idx(gold, P.SOLUTION_GOR, TT.DL, 1000)
    g = changed(gold, i, unit_as_printed="Sm³/Sm³")
    for printed in ("Sm3/Sm3", "sm3/sm3.", "Sm 3 / Sm 3"):
        pr = next(p for p in score(changed(g, i, unit_as_printed=printed), g).pairs if p.gold == i)
        assert pr.unit_ok, printed
    pr = next(p for p in score(changed(g, i, unit_as_printed="m3/m3"), g).pairs if p.gold == i)
    assert not pr.unit_ok  # a different unit still counts


def test_restatement_in_other_units_is_ignored(gold) -> None:
    # The bubble point printed again in barg is the same value, not an extra.
    i = idx(gold, P.BUBBLE_POINT_PRESSURE, TT.CCE)
    pred = gold.model_copy(deep=True)
    pred.values.append(pred.values[i].model_copy(update={"value": 172.37,
                                                         "unit_as_printed": "barg"}))
    s = score(pred, gold)
    assert s.ignored == [len(gold.values)] and s.extra == []
    assert s.overall.precision == 1 and s.overall.ignored == 1
    assert s.overall.pred == len(gold.values)


def test_restatement_with_another_value_is_still_extra(gold) -> None:
    i = idx(gold, P.BUBBLE_POINT_PRESSURE, TT.CCE)
    pred = gold.model_copy(deep=True)
    pred.values.append(pred.values[i].model_copy(update={"value": 180.0,
                                                         "unit_as_printed": "barg"}))
    s = score(pred, gold)
    assert s.ignored == [] and s.extra == [len(gold.values)]
    assert s.overall.precision < 1
