"""Itoro's labeling conventions (pvt_agent.label_conventions) on synthetic records."""

from __future__ import annotations

import pytest

from pvt_agent import labeling as L
from pvt_agent.label_conventions import prefill
from pvt_agent.schema import PVTProperty as P
from pvt_agent.schema import Quantity
from pvt_agent.schema import TestType as TT  # noqa: N814
from pvt_agent.validation.synthetic import clean_black_oil_record


@pytest.fixture
def rec():
    return clean_black_oil_record()


def idx(record, prop: P, tt: TT) -> int:
    return next(i for i, v in enumerate(record.values) if v.property == prop and v.test_type == tt)


def changed(record, i: int, **update):
    out = record.model_copy(deep=True)
    out.values[i] = out.values[i].model_copy(update=update)
    return out


def with_provenance(record, i: int, **update):
    v = record.values[i]
    return changed(record, i, provenance=v.provenance.model_copy(update=update))


def only(c: L.Comparison) -> tuple[str, str] | None:
    """(answer, resolved_by) of the comparison's single item, or None."""
    assert len(c.items) == 1, [it.kind for it in c.items]
    p = prefill(c).get(c.items[0].item_id)
    return (p.answer, p.resolved_by.removeprefix("resolved by convention: ")) if p else None


# -- units_as_printed ------------------------------------------------------------------


def test_descriptor_seen_by_both_readers_becomes_the_unit(rec) -> None:
    i = idx(rec, P.RELATIVE_VOLUME, TT.CCE)   # Reader A: no unit, basis "V/Vsat"
    b = changed(rec, i, unit_as_printed="V/Vsat", basis=None)
    assert only(L.compare(rec, b)) == ("b", "units_as_printed")


def test_descriptor_only_one_reader_saw_is_left_for_itoro(rec) -> None:
    i = idx(rec, P.RELATIVE_VOLUME, TT.CCE)
    b = changed(rec, i, unit_as_printed="V/Vb", basis=None)
    assert only(L.compare(rec, b)) is None


def test_reference_condition_moves_from_unit_to_temperature(rec) -> None:
    i = idx(rec, P.STOCK_TANK_API_OR_DENSITY, TT.SEPARATOR)
    a = changed(rec, i, unit_as_printed="°API @ 60°F.")
    assert only(L.compare(a, rec)) == ("b; temperature=60 °F", "units_as_printed")


def test_longer_unit_printed_verbatim_wins(rec) -> None:
    i = idx(rec, P.OIL_FVF, TT.SEPARATOR)
    a = with_provenance(changed(rec, i, unit_as_printed="rb/STB"), i, raw_snippet="1.32 rb/STB sep")
    b = changed(a, i, unit_as_printed="rb/STB sep")
    assert only(L.compare(a, b)) == ("b", "units_as_printed")


# -- conditions_printed_only -------------------------------------------------------------


def test_pressure_from_elsewhere_on_the_page_is_not_attached(rec) -> None:
    i = idx(rec, P.OIL_VISCOSITY, TT.DL)
    a = changed(rec, i, test_type=TT.UNKNOWN, pressure=None)
    a = with_provenance(a, i, raw_snippet="Viscosity at bubble point 0.46 cP")
    b = changed(a, i, pressure=Quantity(value=2500, unit="psig"))
    assert only(L.compare(a, b)) == ("a", "conditions_printed_only")


def test_pressure_printed_with_the_value_is_attached(rec) -> None:
    i = idx(rec, P.OIL_VISCOSITY, TT.DL)
    a = changed(rec, i, test_type=TT.UNKNOWN, pressure=None)
    a = with_provenance(a, i, raw_snippet="Viscosity at 2500 psig 0.46 cP")
    b = changed(a, i, pressure=Quantity(value=2500, unit="psig"))
    assert only(L.compare(a, b)) == ("b", "conditions_printed_only")


def test_bubble_point_is_not_its_own_pressure_condition(rec) -> None:
    i = idx(rec, P.BUBBLE_POINT_PRESSURE, TT.CCE)
    b = changed(rec, i, pressure=Quantity(value=2500, unit="psig"))
    assert only(L.compare(rec, b)) == ("a", "conditions_printed_only")


def test_different_test_types_are_left_for_itoro(rec) -> None:
    i = idx(rec, P.BUBBLE_POINT_PRESSURE, TT.CCE)
    assert only(L.compare(rec, changed(rec, i, test_type=TT.UNKNOWN))) is None


# -- values only one reader found -----------------------------------------------------------


def extra_b(rec, **fields):
    """rec as Reader A; Reader B = rec plus one extra value."""
    base = rec.values[idx(rec, P.RESERVOIR_TEMPERATURE, TT.UNKNOWN)]
    prov = base.provenance.model_copy(update={k: fields.pop(k) for k in
                                              ("page", "raw_snippet", "table_label") if k in fields})
    b = rec.model_copy(deep=True)
    b.values.append(base.model_copy(update={"provenance": prov, **fields}))
    return L.compare(rec, b)


def test_title_temperature_is_dropped_when_the_table_carries_it(rec) -> None:
    # The CCE table (page 2) values carry 200 °F.
    c = extra_b(rec, page=2, raw_snippet="PRESSURE-VOLUME RELATIONS AT 200°F.", test_type=TT.CCE)
    assert only(c) == ("drop", "reservoir_temperature_explicit")


def test_explicit_reservoir_temperature_is_kept(rec) -> None:
    c = extra_b(rec, page=6, raw_snippet="Reservoir Temperature 200°F.")
    assert only(c) == ("keep", "reservoir_temperature_explicit")


def test_separator_volume_factor_is_not_bo(rec) -> None:
    i = idx(rec, P.OIL_FVF, TT.SEPARATOR)
    b = rec.model_copy(deep=True)
    b.values.append(b.values[i].model_copy(update={
        "value": 1.169, "basis": "(4) Separator Volume Factor: bbl oil at P and T per STB"}))
    assert only(L.compare(rec, b)) == ("drop", "separator_volume_factor_not_bo")


def test_footnote_bubble_point_merges_into_the_cce_value(rec) -> None:
    i = idx(rec, P.BUBBLE_POINT_PRESSURE, TT.CCE)
    pb = rec.values[i]
    b = rec.model_copy(deep=True)
    b.values.append(pb.model_copy(update={"test_type": TT.SEPARATOR, "provenance": pb.provenance.model_copy(
        update={"page": 4, "raw_snippet": "(3) saturated oil at 2500 psig and 200°F"})}))
    assert only(L.compare(rec, b)) == (f"merge p.{pb.provenance.page}", "footnote_bubble_point")


# -- rule_flag_keep --------------------------------------------------------------------------


def test_rule_flag_kept_only_for_findings_not_about_the_reading(rec) -> None:
    gauge = L.Item(1, "rule_flag", 0, 0, ["R1 warn: pressure condition: 'PSI' does not say "
                                          "gauge or absolute; look for the report's convention"])
    digit = L.Item(2, "rule_flag", 1, 1, ["R7 error: looks like a decimal shift"])
    c = L.Comparison(rec.report_id, rec, rec, [(0, 0), (1, 1)], [gauge, digit])
    got = prefill(c)
    assert got[1].answer == "keep" and 2 not in got


# -- reservoir_conditions_unknown -------------------------------------------------------------


def test_reservoir_condition_row_takes_the_unknown_reading(rec) -> None:
    i = idx(rec, P.RESERVOIR_TEMPERATURE, TT.UNKNOWN)
    assert only(L.compare(rec, changed(rec, i, test_type=TT.DST))) == (
        "a", "reservoir_conditions_unknown")


def test_record_convention_sets_reservoir_conditions_unknown(rec) -> None:
    from pvt_agent.label_conventions import apply_record_conventions
    from pvt_agent.schema import LabelSource

    i = idx(rec, P.RESERVOIR_PRESSURE, TT.UNKNOWN)
    out, n = apply_record_conventions(changed(rec, i, test_type=TT.DST))
    assert n["reservoir_conditions_unknown"] == 1 and out.values[i].test_type == TT.UNKNOWN
    assert out.values[i].label_source == LabelSource.ADJUDICATED_BY_ITORO


def test_dl_residual_oil_gravity_becomes_oil_density(rec) -> None:
    from pvt_agent.label_conventions import apply_record_conventions

    i = idx(rec, P.STOCK_TANK_API_OR_DENSITY, TT.SEPARATOR)
    out, n = apply_record_conventions(changed(rec, i, test_type=TT.DL, value=35.6))
    v = out.values[i]
    assert n["residual_oil_is_oil_density"] == 1
    assert (v.property, v.unit_as_printed, v.basis) == (P.OIL_DENSITY, "°API", "residual oil")
