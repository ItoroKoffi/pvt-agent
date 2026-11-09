"""Validation rules on synthetic records only (no labels, no report data).

The clean synthetic black oil must pass with no errors; each injected error
must be caught by the rule meant to catch it.
"""

from __future__ import annotations

import pytest

from pvt_agent.schema import PVTProperty as P
from pvt_agent.schema import TestType as TT  # noqa: N814
from pvt_agent.validation import perturb
from pvt_agent.validation.rules import Action, Severity, run_checks
from pvt_agent.validation.synthetic import clean_black_oil_record


@pytest.fixture(scope="module")
def clean():
    return clean_black_oil_record()


def first(record, prop: P, test_type: TT) -> int:
    return next(i for i, v in enumerate(record.values)
                if v.property == prop and v.test_type == test_type)


def with_value(record, i: int, **changes):
    rec = record.model_copy(deep=True)
    rec.values[i] = rec.values[i].model_copy(update=changes)
    return rec


# -- the clean record ------------------------------------------------------------


def test_clean_record_has_no_errors_or_warnings(clean) -> None:
    report = run_checks(clean)
    assert report.ok, [r.message for r in report.errors]
    assert report.warnings == [], [r.message for r in report.warnings]
    # Only informational notes remain: DL vs corrected rows, explained by test type.
    assert {r.rule_id for r in report.results} <= {"R9"}


# -- one injected error each -------------------------------------------------------


@pytest.mark.parametrize("name", list(perturb.INJECTORS))
def test_injected_error_caught_by_its_rule(clean, name: str) -> None:
    perturbed, info = perturb.INJECTORS[name](clean)
    report = run_checks(perturbed)
    assert report.fired(info.expected_rule), (
        f"{name}: expected {info.expected_rule}, got "
        f"{[(r.rule_id, r.severity.value, r.message) for r in report.results if r.severity != 'info']}")
    # And the finding points at an injected value.
    involved = {i for r in report.by_rule(info.expected_rule) for i in r.values}
    assert involved & set(info.values)


@pytest.mark.parametrize("factor", [10.0, 0.1])
@pytest.mark.parametrize("prop", [P.SOLUTION_GOR, P.OIL_FVF])
def test_decimal_shift_both_ways(clean, factor: float, prop: P) -> None:
    rows = perturb._dl_rows(clean, prop)
    perturbed, info = perturb.decimal_shift(clean, i=rows[len(rows) // 2], factor=factor)
    r7 = run_checks(perturbed).by_rule("R7")
    assert [r.values for r in r7] == [info.values]  # only the shifted value, not its neighbours
    assert r7[0].suggested_action is Action.REREAD_PAGE_VISION


def test_expected_actions(clean) -> None:
    cases = {
        "unit_swap": Action.REREAD_PAGE_VISION,
        "gauge_absolute_mixup": Action.SEARCH_OTHER_SECTION,
        "broken_dl_trend": Action.REREAD_PAGE_VISION,
        "dl_corrected_mixup": Action.SEARCH_OTHER_SECTION,
        "conflicting_duplicate": Action.ASK_USER,
    }
    for name, action in cases.items():
        perturbed, info = perturb.INJECTORS[name](clean)
        actions = {r.suggested_action for r in run_checks(perturbed).by_rule(info.expected_rule)}
        assert action in actions, name


def test_injectors_do_not_modify_their_input(clean) -> None:
    before = clean.model_dump()
    for injector in perturb.INJECTORS.values():
        injector(clean)
    assert clean.model_dump() == before


def test_injector_without_target_raises() -> None:
    empty = clean_black_oil_record().model_copy(update={"values": []})
    with pytest.raises(perturb.InjectionError):
        perturb.decimal_shift(empty)


# -- other rule behaviour ----------------------------------------------------------


def test_r1_bare_psi_is_ambiguous_warning(clean) -> None:
    i = first(clean, P.RESERVOIR_PRESSURE, TT.UNKNOWN)
    r1 = run_checks(with_value(clean, i, unit_as_printed="psi")).by_rule("R1")
    assert [(r.severity, r.suggested_action) for r in r1] == [(Severity.WARN, Action.SEARCH_OTHER_SECTION)]


def test_r1_unrecognised_unit(clean) -> None:
    i = first(clean, P.OIL_VISCOSITY, TT.DL)
    r1 = run_checks(with_value(clean, i, unit_as_printed="cpx")).by_rule("R1")
    assert r1[0].severity is Severity.ERROR and "not recognised" in r1[0].message


def test_r2_suggests_unit_conversion_when_another_unit_fits(clean) -> None:
    # 720 printed with g/cm3, but it is plausible as kg/m3 (0.72 g/cm3).
    i = first(clean, P.OIL_DENSITY, TT.DL)
    r2 = run_checks(with_value(clean, i, value=720.0)).by_rule("R2")
    assert r2[0].suggested_action is Action.CONVERT_UNITS and "kg/m3" in r2[0].message


def test_r2_out_of_range_without_alternative_rereads(clean) -> None:
    i = first(clean, P.GAS_GRAVITY, TT.SEPARATOR)
    r2 = run_checks(with_value(clean, i, value=3.5)).by_rule("R2")
    assert r2[0].suggested_action is Action.REREAD_PAGE_VISION


def test_r4_relative_volume_above_one_above_pb(clean) -> None:
    i = next(k for k, v in enumerate(clean.values)
             if v.property == P.RELATIVE_VOLUME and v.pressure.value == 3500)
    r4 = run_checks(with_value(clean, i, value=1.011)).by_rule("R4")
    assert r4 and "above Pb" in r4[0].message


def test_r5_pb_above_reservoir_pressure_warns(clean) -> None:
    i = first(clean, P.RESERVOIR_PRESSURE, TT.UNKNOWN)
    r5 = run_checks(with_value(clean, i, value=2000.0)).by_rule("R5")
    assert [r.severity for r in r5] == [Severity.WARN]


def test_r8_correlation_deviation_is_only_a_warning(clean) -> None:
    # Bofb 1.75 vs Standing ~1.37 and VB ~1.36: about 28% off both.
    i = first(clean, P.OIL_FVF, TT.SEPARATOR)
    report = run_checks(with_value(clean, i, value=1.75))
    r8 = report.by_rule("R8")
    assert [r.severity for r in r8] == [Severity.WARN]
    assert r8[0].suggested_action is Action.NONE


def test_r7_value_far_from_correlation(clean) -> None:
    i = first(clean, P.OIL_FVF, TT.SEPARATOR)
    r7 = run_checks(with_value(clean, i, value=13.2)).by_rule("R7")
    assert r7 and "correlation estimate" in r7[0].message


def test_r8_skipped_without_inputs(clean) -> None:
    i = first(clean, P.STOCK_TANK_API_OR_DENSITY, TT.SEPARATOR)
    rec = clean.model_copy(deep=True)
    del rec.values[i]
    r8 = run_checks(rec).by_rule("R8")
    assert r8[0].severity is Severity.INFO and "api" in r8[0].message


def test_report_summary(clean) -> None:
    perturbed, _ = perturb.broken_dl_trend(clean)
    s = run_checks(perturbed).summary()
    assert s["errors"] >= 1 and s["by_rule"]["R3"]["error"] >= 1
    assert "reread_page_vision" in s["actions"]


# -- dev tuning 2026-11-06 (see config.py) ----------------------------------------


def test_r1_footnote_unit_is_info_not_warning(clean) -> None:
    i = first(clean, P.SOLUTION_GOR, TT.DL)
    rec = with_value(clean, i, unit_as_printed=None,
                     basis="(1) cubic feet of gas at 14.7 psia and 60°F per barrel of residual oil")
    r1 = [r for r in run_checks(rec).by_rule("R1") if i in r.values]
    assert r1 and all(r.severity is Severity.INFO for r in r1)


def test_r2_heavy_dl_gas_is_plausible_but_separator_gas_is_not(clean) -> None:
    sep = first(clean, P.GAS_GRAVITY, TT.SEPARATOR)
    dl = with_value(clean, sep, test_type=TT.DL, value=2.13)
    assert not run_checks(dl).fired("R2")
    assert run_checks(with_value(clean, sep, value=2.13)).fired("R2")


def test_r6_flash_above_dl_is_info_separator_above_dl_warns(clean) -> None:
    i = first(clean, P.OIL_FVF, TT.SEPARATOR)
    bodb = max(v.value for v in clean.values if v.property == P.OIL_FVF and v.test_type == TT.DL)
    sep = run_checks(with_value(clean, i, value=bodb + 0.05)).by_rule("R6")
    flash = run_checks(with_value(clean, i, value=bodb + 0.05, test_type=TT.FLASH)).by_rule("R6")
    assert [r.severity for r in sep] == [Severity.WARN]
    assert [r.severity for r in flash] == [Severity.INFO]


def test_r9_ignores_cells_of_one_separator_table(clean) -> None:
    # Separator-stage GOR and stock-tank GOR at the same stage, same table.
    i = first(clean, P.SOLUTION_GOR, TT.SEPARATOR)
    rec = clean.model_copy(deep=True)
    rec.values.append(rec.values[i].model_copy(update={"value": 30.0}))
    assert not [r for r in run_checks(rec).by_rule("R9") if r.severity is Severity.WARN]
    # The same quantity printed on another page still conflicts.
    other = rec.values[-1]
    rec.values[-1] = other.model_copy(update={
        "provenance": other.provenance.model_copy(update={"page": 9})})
    assert [r for r in run_checks(rec).by_rule("R9") if r.severity is Severity.WARN]


def test_oil_density_in_api_is_checked_as_g_cm3(clean) -> None:
    # DL residual oil printed as 35.6 °API = 0.846 g/cm3: inside the R2 range.
    i = first(clean, P.OIL_DENSITY, TT.DL)
    rec = with_value(clean, i, value=35.6, unit_as_printed="°API")
    assert not [r for r in run_checks(rec).results if i in r.values and r.rule_id in ("R1", "R2")]


# -- R12 table consistency -------------------------------------------------------------


def _dl(record, prop: P) -> list[int]:
    return [i for i, v in enumerate(record.values) if v.property == prop and v.test_type == TT.DL]


def r12(record) -> list:
    return [r for r in run_checks(record).results if r.rule_id == "R12"]


def test_r12_unit_from_another_column(clean) -> None:
    i = _dl(clean, P.SOLUTION_GOR)[2]
    bo_unit = clean.values[_dl(clean, P.OIL_FVF)[0]].unit_as_printed
    (finding,) = r12(with_value(clean, i, unit_as_printed=bo_unit))
    assert finding.severity == Severity.WARN and finding.values == (i,)
    assert finding.suggested_action == Action.REREAD_PAGE_VISION and finding.target


def test_r12_one_row_pressure_read_as_absolute(clean) -> None:
    i = _dl(clean, P.OIL_FVF)[3]
    p = clean.values[i].pressure
    (finding,) = r12(with_value(clean, i, pressure=p.model_copy(update={"unit": "psia"})))
    assert finding.values == (i,) and "row pressure unit" in finding.message


def test_r12_reference_basis_minority(clean) -> None:
    i = _dl(clean, P.SOLUTION_GOR)[1]
    findings = r12(with_value(clean, i, basis="scf per barrel of stock tank oil"))
    assert [f.values for f in findings] == [(i,)] and "reference basis" in findings[0].message


def test_r12_needs_a_strict_majority(clean) -> None:
    rec = clean.model_copy(deep=True)
    idx = _dl(rec, P.SOLUTION_GOR)[:4]
    rec.values = [v for k, v in enumerate(rec.values) if k in idx or v.property != P.SOLUTION_GOR]
    rs = [k for k, v in enumerate(rec.values) if v.property == P.SOLUTION_GOR]
    for k in rs[:2]:  # two and two: no majority, nothing to say
        rec.values[k] = rec.values[k].model_copy(update={"unit_as_printed": "SCF/STB"})
    assert r12(rec) == []


def test_r12_catches_a_row_pressure_gauge_corruption(clean) -> None:
    import random
    i = _dl(clean, P.OIL_DENSITY)[2]
    bad, _ = perturb.corrupt_gauge_absolute_mixup(clean.values[i], random.Random(0), [])
    assert [f.values for f in r12(with_value(clean, i, pressure=bad.pressure))] == [(i,)]


# -- crash fix after the freeze (docs/findings.md) -----------------------------


@pytest.mark.parametrize("prop,test_type,value", [
    (P.BUBBLE_POINT_PRESSURE, TT.CCE, -2500.0),          # Standing Rs: complex
    (P.SOLUTION_GOR, TT.SEPARATOR, -620.0),              # Standing / VB Pb: complex
    (P.GAS_GRAVITY, TT.SEPARATOR, -0.8),                 # Standing Bo: math.sqrt domain error
    (P.OIL_FVF, TT.SEPARATOR, 0.0),                      # R7 message: ratio 0
    (P.STOCK_TANK_API_OR_DENSITY, TT.SEPARATOR, 3.5e7),  # 10**x overflow
])
def test_correlation_rules_survive_impossible_inputs(clean, prop: P, test_type: TT,
                                                     value: float) -> None:
    # A corrupted or misread value used to crash R7/R8 instead of being
    # flagged; the estimates it spoils are now left out.
    rec = with_value(clean, first(clean, prop, test_type), value=value)
    report = run_checks(rec)
    assert report.results  # the checks ran to the end
