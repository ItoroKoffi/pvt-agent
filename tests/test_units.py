"""pvt_agent.validation.units: parsing, conversion, gauge/absolute, basis."""

from __future__ import annotations

import pytest

from pvt_agent.schema import PVTProperty as P
from pvt_agent.schema import TestType as TT  # noqa: N814 (pytest must not collect "TestType")
from pvt_agent.validation.units import (
    Basis,
    Kind,
    api_to_sg,
    convert,
    density_to_api,
    normalize_unit,
    parse_unit,
    reference_basis,
    sg_to_api,
    split_unit_qualifiers,
    unit_from_description,
)


@pytest.mark.parametrize(
    "raw, canonical",
    [
        ("psig", "psig"), ("PSIG", "psig"), ("p.s.i.g.", "psig"), ("psi (a)", "psia"),
        ("ps1g", "psig"),  # OCR: 1 for i
        ("barg", "barg"), ("bar (a)", "bara"), ("kPa(a)", "kPaa"), ("kg/cm²", "kg/cm2"),
        ("kg/cm2 g", "kg/cm2g"), ("atm", "atm"),
        ("°F", "°F"), ("deg F", "°F"), ("oF", "°F"), ("º C", "°C"), ("K", "K"),
        ("SCF/BBL", "scf/bbl"), ("scf per STB", "scf/STB"), ("Sm³/Sm³", "Sm3/Sm3"),
        ("bbl/bbl", "bbl/bbl"), ("res bbl/STB", "rb/STB"), ("V/Vr", "V/Vr"),
        ("g/cc", "g/cm3"), ("gm/cc", "g/cm3"), ("kg/m3", "kg/m3"), ("deg API", "°API"),
        ("cp", "cP"), ("mPas", "cP"), ("mPa.s", "cP"), ("mPa·s", "cP"),
        ("1/psi", "1/psi"), ("vol/vol/psi", "1/psi"), ("(air=1)", ""),
    ],
)
def test_parse_tolerates_print_and_ocr_variants(raw: str, canonical: str) -> None:
    unit = parse_unit(raw)
    assert unit is not None, normalize_unit(raw)
    assert unit.canonical == canonical


def test_same_text_resolves_by_expected_kind() -> None:
    assert parse_unit("m3/m3", Kind.GOR).kind is Kind.GOR
    assert parse_unit("m3/m3", Kind.FVF).kind is Kind.FVF


@pytest.mark.parametrize(
    "value, unit, kind, expected",
    [
        (100, "psig", Kind.PRESSURE, 114.696),
        (100, "psia", Kind.PRESSURE, 100.0),
        (10, "barg", Kind.PRESSURE, (10 + 1.01325) * 14.503774),
        (1, "bara", Kind.PRESSURE, 14.503774),
        (1, "atm", Kind.PRESSURE, 14.695949),
        (101.325, "kPa(a)", Kind.PRESSURE, 14.695949),
        (0, "kg/cm2g", Kind.PRESSURE, 14.695949),  # 0 gauge = 1 atm absolute
        (72.8, "°C", Kind.TEMPERATURE, 163.04),
        (300, "K", Kind.TEMPERATURE, 80.33),
        (1, "Sm3/Sm3", Kind.GOR, 5.614583),
        (111.8, "Sm3/Sm3", Kind.GOR, 627.71),
        (1.3, "m3/Sm3", Kind.FVF, 1.3),
        (720, "kg/m3", Kind.DENSITY, 0.72),
        (0.790, "mPas", Kind.VISCOSITY, 0.79),
        (1e-4, "1/bar", Kind.COMPRESSIBILITY, 6.8948e-6),
    ],
)
def test_convert_to_field_units(value: float, unit: str, kind: Kind, expected: float) -> None:
    c = convert(value, unit, kind)
    assert c.ok, c.message
    assert c.value == pytest.approx(expected, rel=1e-4)


@pytest.mark.parametrize("unit", ["psi", "bar", "kPa", "MPa", "kg/cm2"])
def test_bare_pressure_units_are_ambiguous(unit: str) -> None:
    c = convert(100, unit, Kind.PRESSURE)
    assert not c.ok and c.problem == "ambiguous_gauge" and c.value is None


def test_ambiguous_pressure_with_assumption_is_flagged() -> None:
    g = convert(100, "psi", Kind.PRESSURE, assume_gauge="gauge")
    a = convert(100, "psi", Kind.PRESSURE, assume_gauge="absolute")
    assert g.value == pytest.approx(114.696, rel=1e-5) and g.flags == ("assumed_gauge",)
    assert a.value == 100 and a.flags == ("assumed_absolute",)


def test_problems_reported() -> None:
    assert convert(1.3, "psig", Kind.FVF).problem == "wrong_kind"
    assert convert(1.3, "furlongs", Kind.FVF).problem == "unrecognized"
    assert convert(2500, None, Kind.PRESSURE).problem == "missing"
    # Ratios are often printed without a unit; that is fine.
    assert convert(1.3, None, Kind.FVF).ok
    assert convert(0.8, "", Kind.DIMENSIONLESS).ok


def test_stock_tank_oil_accepts_api_or_density() -> None:
    kinds = (Kind.API, Kind.DENSITY)
    assert convert(35, "°API", kinds).kind is Kind.API
    assert convert(0.85, "g/cm3", kinds).kind is Kind.DENSITY


def test_api_sg_round_trip() -> None:
    assert api_to_sg(10) == pytest.approx(1.0)  # 10 °API is water
    assert api_to_sg(35) == pytest.approx(0.8498, abs=1e-4)
    assert sg_to_api(api_to_sg(42.3)) == pytest.approx(42.3)
    assert density_to_api(0.8490) == pytest.approx(35.0, abs=0.2)


@pytest.mark.parametrize(
    "prop, test_type, unit, text, expected, stated, conflict",
    [
        (P.SOLUTION_GOR, TT.DL, "scf/bbl", "per barrel of residual oil", Basis.RESIDUAL_OIL, Basis.RESIDUAL_OIL, False),
        (P.OIL_FVF, TT.DL, "V/Vr", None, Basis.RESIDUAL_OIL, Basis.RESIDUAL_OIL, False),
        (P.OIL_FVF, TT.SEPARATOR, "rb/STB", None, Basis.STOCK_TANK, Basis.STOCK_TANK, False),
        (P.SOLUTION_GOR, TT.DL, "scf/bbl", None, Basis.RESIDUAL_OIL, None, False),  # nothing stated
        # The mix-ups this exists for:
        (P.OIL_FVF, TT.DL, "rb/STB", None, Basis.RESIDUAL_OIL, Basis.STOCK_TANK, True),
        (P.SOLUTION_GOR, TT.CORRECTED_TO_SEPARATOR, "scf/bbl", "per bbl residual oil",
         Basis.STOCK_TANK, Basis.RESIDUAL_OIL, True),
    ],
)
def test_reference_basis(prop, test_type, unit, text, expected, stated, conflict) -> None:
    b = reference_basis(prop, test_type, unit, text)
    assert (b.expected, b.stated, b.conflict) == (expected, stated, conflict)


def test_basis_unclear_when_both_stated() -> None:
    b = reference_basis(P.OIL_FVF, TT.CORRECTED_TO_SEPARATOR, None,
                        "residual oil volumes adjusted to stock tank")
    assert b.unclear and b.conflict


def test_basis_only_for_rs_and_bo() -> None:
    assert reference_basis(P.OIL_VISCOSITY, TT.DL, "cp", "residual").expected is None


# -- dev tuning 2026-11-06: printed qualifiers, footnote units, metric basis -------


@pytest.mark.parametrize("raw, kinds, canonical, basis", [
    ("°API @ 60°F.", (Kind.API, Kind.DENSITY), "°API", None),
    ("SCF per Tank Barrel At 60°F", (Kind.GOR,), "scf/STB", Basis.STOCK_TANK),
    ("m3/Sm3 Resid oi", (Kind.FVF,), "m3/Sm3", Basis.RESIDUAL_OIL),  # cut off on the page
    ("Sm3/Sm3 STO", (Kind.GOR,), "Sm3/Sm3", Basis.STOCK_TANK),
])
def test_unit_with_printed_qualifier(raw, kinds, canonical, basis) -> None:
    u = parse_unit(raw, kinds)
    assert u is not None and u.canonical == canonical and u.basis == basis


def test_split_unit_qualifiers_returns_reference_temperature() -> None:
    q = split_unit_qualifiers("°API @ 60°F.")
    assert (q.core, q.reference_temperature) == ("°API", (60.0, "°F"))


@pytest.mark.parametrize("text, kind, canonical", [
    ("(1) cubic feet of gas at 14.7 psia and 60°F per barrel of residual oil at 60°F",
     Kind.GOR, "scf/bbl"),
    ("(4) cubic feet of gas at indicated pressure and temperature per cubic foot at 14.7 "
     "psia and 60°F", Kind.GAS_FVF, "ft3/scf"),
    ("Rsd: standard m3 gas per m3 residual oil at 15 C and atm P", Kind.GOR, "m3/m3"),
    ("Bg: m3 gas at T and P per standard m3 gas", Kind.GAS_FVF, "m3/Sm3"),
    ("separator test 450 psig to 0; (1) cu ft gas at 14.7 psia and 60°F per barrel of oil",
     Kind.GOR, "scf/bbl"),
])
def test_unit_from_footnote_text(text, kind, canonical) -> None:
    u = unit_from_description(text, kind)
    assert u is not None and u.canonical == canonical


def test_no_unit_from_text_without_a_described_unit() -> None:
    assert unit_from_description("incremental gas gravity", Kind.GOR) is None
    assert unit_from_description(None, Kind.GOR) is None


def test_convert_uses_footnote_unit_and_flags_it() -> None:
    c = convert(425, None, Kind.GOR, description="cubic feet of gas per barrel of residual oil")
    assert c.ok and c.value == 425 and "unit_from_description" in c.flags
    assert not convert(425, None, Kind.GOR).ok


def test_sm3_alone_states_no_basis() -> None:
    # DL residual oil is measured at standard conditions too: "per Sm3 residual oil".
    b = reference_basis(P.OIL_FVF, TT.DL, "m3/Sm3", "bubble point oil per Sm3 residual oil")
    assert not b.conflict and b.stated == Basis.RESIDUAL_OIL
