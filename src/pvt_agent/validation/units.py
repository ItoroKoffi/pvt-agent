"""
Units as printed in PVT reports: parsing, conversion to field units, and
the reference basis of Rs and Bo.

Field units used internally (FIELD_UNIT):
    pressure psia, temperature °F, GOR scf/bbl, oil FVF bbl/bbl,
    gas FVF ft3/scf, density g/cm3, gravity °API, viscosity cP,
    compressibility 1/psi.

Three things this module will not do silently:

1. Guess gauge vs absolute. "psig", "barg", "kPa(a)", "atm" are explicit; a
   bare "psi", "bar", "kPa", "MPa" or "kg/cm2" is AMBIGUOUS. convert()
   refuses it unless the caller passes assume_gauge=..., and then marks the
   result with an "assumed_gauge" / "assumed_absolute" flag.

2. Mix up a unit's kind. Units are looked up for the kind the property
   needs first ("m3/m3" is a GOR for Rs and an FVF for Bo); a unit of
   another kind ("psig" printed for a Bo) comes back as problem "wrong_kind".

3. Mix up the reference basis of Rs and Bo. Differential liberation (DL)
   values are per barrel of RESIDUAL oil; separator and
   corrected-to-separator values are per STOCK-TANK barrel. The numbers
   look alike but are not comparable. reference_basis() says which basis a
   value should have (from its test type) and which basis its unit/basis
   text states, and reports a conflict. Conversion never changes basis.

OCR tolerance: units are lowercased and stripped of spaces, dots and
brackets before lookup, so "p.s.i.g.", "PSIG", "kPa (a)" and "mPa.s" all
parse. "deg F", "oF" (an OCR'd degree sign) and "°F" are the same unit.

Printed qualifiers: old reports often print a basis word or a reference
condition inside the unit ("Sm3/Sm3 Resid oil", "m3/Sm3 STO",
"°API @ 60°F.", "SCF per Tank Barrel At 60°F"). parse_unit() strips them
(split_unit_qualifiers) and keeps the basis word as the unit's basis.

Footnote units: many tables print no unit in the column, only a footnote
such as "(1) cubic feet of gas at 14.7 psia and 60°F per barrel of
residual oil". Labels keep unit_as_printed empty and put that text in
basis; convert(description=...) reads the unit from it
(unit_from_description) and flags the result "unit_from_description".

Standard conditions: 1 Sm3/Sm3 is taken as 5.6146 scf/bbl. The 15 °C vs
60 °F standard-condition difference (~0.1%) is ignored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Literal

from pvt_agent.schema import PVTProperty, TestType

# --------------------------------------------------------------------------
# Kinds, bases, constants
# --------------------------------------------------------------------------


class Kind(StrEnum):
    PRESSURE = "pressure"
    TEMPERATURE = "temperature"
    GOR = "gor"
    FVF = "fvf"  # oil formation volume factor (a volume ratio)
    GAS_FVF = "gas_fvf"
    DENSITY = "density"
    API = "api"
    VISCOSITY = "viscosity"
    COMPRESSIBILITY = "compressibility"
    DIMENSIONLESS = "dimensionless"


class Basis(StrEnum):
    """What 'per barrel' refers to for Rs and Bo."""

    STOCK_TANK = "stock_tank"  # per STB: separator, flash, corrected values
    RESIDUAL_OIL = "residual_oil"  # per barrel of DL residual oil at 60 °F


FIELD_UNIT: dict[Kind, str] = {
    Kind.PRESSURE: "psia",
    Kind.TEMPERATURE: "°F",
    Kind.GOR: "scf/bbl",
    Kind.FVF: "bbl/bbl",
    Kind.GAS_FVF: "ft3/scf",
    Kind.DENSITY: "g/cm3",
    Kind.API: "°API",
    Kind.VISCOSITY: "cP",
    Kind.COMPRESSIBILITY: "1/psi",
    Kind.DIMENSIONLESS: "",
}

ATM_PSI = 14.695949  # 1 standard atmosphere
PSI_PER_BAR = 14.503774
PSI_PER_KPA = 0.14503774
PSI_PER_KGCM2 = 14.223343  # 1 kgf/cm2 ("technical atmosphere")
SCF_PER_BBL_PER_M3_M3 = 5.614583  # 35.31467 ft3/m3 / 6.289811 bbl/m3
FT3_PER_BBL = 5.614583
WATER_DENSITY_60F = 0.999016  # g/cm3, to turn a 60 °F density into SG

# Which unit kind each property is printed in. Stock-tank oil may be given
# as °API or as a density, so that property accepts both.
PROPERTY_KINDS: dict[PVTProperty, tuple[Kind, ...]] = {
    PVTProperty.RESERVOIR_TEMPERATURE: (Kind.TEMPERATURE,),
    PVTProperty.RESERVOIR_PRESSURE: (Kind.PRESSURE,),
    PVTProperty.BUBBLE_POINT_PRESSURE: (Kind.PRESSURE,),
    PVTProperty.SOLUTION_GOR: (Kind.GOR,),
    PVTProperty.OIL_FVF: (Kind.FVF,),
    PVTProperty.OIL_VISCOSITY: (Kind.VISCOSITY,),
    # Oil density is usually a density; the gravity of DL residual oil is
    # often printed in °API instead (6407/9-1: "35.6°API @ 60°F").
    PVTProperty.OIL_DENSITY: (Kind.DENSITY, Kind.API),
    PVTProperty.STOCK_TANK_API_OR_DENSITY: (Kind.API, Kind.DENSITY),
    PVTProperty.GAS_GRAVITY: (Kind.DIMENSIONLESS,),
    PVTProperty.GAS_FVF: (Kind.GAS_FVF,),
    PVTProperty.GAS_Z_FACTOR: (Kind.DIMENSIONLESS,),
    PVTProperty.RELATIVE_VOLUME: (Kind.DIMENSIONLESS,),
    PVTProperty.OIL_COMPRESSIBILITY: (Kind.COMPRESSIBILITY,),
}

# Kinds that are often printed without a unit: the value is a pure ratio.
UNITLESS_OK = {Kind.DIMENSIONLESS, Kind.FVF}

# --------------------------------------------------------------------------
# Unit table
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class UnitDef:
    """One recognised unit. Field value = value * scale + add.

    For an ambiguous pressure, `add` is the absolute reading (0) and
    `gauge_add` the offset to use if the caller assumes gauge.
    """

    canonical: str
    kind: Kind
    scale: float = 1.0
    add: float = 0.0
    gauge: bool | None = None  # pressure: True gauge, False absolute, None n/a or ambiguous
    ambiguous: bool = False
    gauge_add: float = 0.0
    basis: Basis | None = None  # basis stated by the unit itself (".../STB")


def _pressure(canonical: str, scale: float, atm_native: float, mode: str) -> UnitDef:
    """A pressure unit: mode 'a' absolute, 'g' gauge, '?' ambiguous."""
    atm = atm_native * scale  # one atmosphere, in psi
    if mode == "a":
        return UnitDef(canonical, Kind.PRESSURE, scale, 0.0, gauge=False)
    if mode == "g":
        return UnitDef(canonical, Kind.PRESSURE, scale, atm, gauge=True)
    return UnitDef(canonical, Kind.PRESSURE, scale, 0.0, ambiguous=True, gauge_add=atm)


_UNITS: dict[Kind, dict[str, UnitDef]] = {k: {} for k in Kind}


def _add(aliases: list[str], unit: UnitDef) -> None:
    for a in aliases:
        _UNITS[unit.kind][a] = unit


# Pressure. Each family: absolute, gauge, and the ambiguous bare form.
for fam, scale, atm_native, forms in [
    ("psi", 1.0, ATM_PSI, {"a": ["psia", "psiabs", "lb/in2a"],
                           "g": ["psig", "psigauge", "lb/in2g"],
                           "?": ["psi", "lb/in2", "lbf/in2"]}),
    ("bar", PSI_PER_BAR, 1.01325, {"a": ["bara", "barabs"], "g": ["barg", "bargauge"],
                                   "?": ["bar", "bars"]}),
    ("kPa", PSI_PER_KPA, 101.325, {"a": ["kpaa", "kpaabs"], "g": ["kpag"], "?": ["kpa"]}),
    ("MPa", PSI_PER_KPA * 1000, 0.101325, {"a": ["mpaa", "mpaabs"], "g": ["mpag"], "?": ["mpa"]}),
    ("kg/cm2", PSI_PER_KGCM2, 1.033227, {"a": ["kg/cm2a", "kgf/cm2a", "ata"],
                                         "g": ["kg/cm2g", "kgf/cm2g", "atu", "atü"],
                                         "?": ["kg/cm2", "kgf/cm2", "kp/cm2", "at"]}),
]:
    for mode, aliases in forms.items():
        suffix = {"a": "a", "g": "g", "?": ""}[mode]
        _add(aliases, _pressure(f"{fam}{suffix}", scale, atm_native, mode))
_add(["atm", "atma"], UnitDef("atm", Kind.PRESSURE, ATM_PSI, 0.0, gauge=False))

# Temperature -> °F.
_add(["°f", "f", "fahrenheit", "°fahrenheit"], UnitDef("°F", Kind.TEMPERATURE))
_add(["°c", "c", "celsius", "°celsius"], UnitDef("°C", Kind.TEMPERATURE, 1.8, 32.0))
_add(["k", "°k", "kelvin"], UnitDef("K", Kind.TEMPERATURE, 1.8, -459.67))
_add(["°r", "rankine", "°rankine"], UnitDef("°R", Kind.TEMPERATURE, 1.0, -459.67))

# GOR -> scf/bbl.
_add(["scf/stb", "ft3/stb", "scf/sto"], UnitDef("scf/STB", Kind.GOR, basis=Basis.STOCK_TANK))
_add(["scf/bbl", "scf/b", "ft3/bbl", "cf/bbl", "scf/rb"], UnitDef("scf/bbl", Kind.GOR))
# Metric "Sm3" is a standard-condition m3 (15 °C, 1 atm). A DL's residual
# oil and a separator test's stock-tank oil are both measured at standard
# conditions, so "Sm3" alone does not state a basis; a printed "STO" or
# "Resid oil" after the unit does (split_unit_qualifiers). Dev tuning: the
# 34/10-7 summary prints "m3/Sm3 Resid oil" for DL values.
_add(["sm3/sm3"], UnitDef("Sm3/Sm3", Kind.GOR, SCF_PER_BBL_PER_M3_M3))
_add(["sm3/stm3"], UnitDef("Sm3/Stm3", Kind.GOR, SCF_PER_BBL_PER_M3_M3, basis=Basis.STOCK_TANK))
_add(["m3/m3", "sm3/m3", "nm3/m3"], UnitDef("m3/m3", Kind.GOR, SCF_PER_BBL_PER_M3_M3))

# Oil FVF -> bbl/bbl (a ratio, so metric and field are the same number).
_add(["rb/stb", "bbl/stb", "resbbl/stb", "rbbl/stb", "rvb/stb"],
     UnitDef("rb/STB", Kind.FVF, basis=Basis.STOCK_TANK))
_add(["m3/sm3", "rm3/sm3"], UnitDef("m3/Sm3", Kind.FVF))  # basis: see Sm3 note above
_add(["m3/stm3", "rm3/stm3"], UnitDef("m3/Stm3", Kind.FVF, basis=Basis.STOCK_TANK))
_add(["bbl/bbl", "rb/bbl", "vol/vol", "v/v", "m3/m3"], UnitDef("bbl/bbl", Kind.FVF))
_add(["v/vr", "vo/vr", "v/vres"], UnitDef("V/Vr", Kind.FVF, basis=Basis.RESIDUAL_OIL))

# Gas FVF -> ft3/scf.
_add(["ft3/scf", "cf/scf"], UnitDef("ft3/scf", Kind.GAS_FVF))
_add(["rb/scf", "bbl/scf"], UnitDef("rb/scf", Kind.GAS_FVF, FT3_PER_BBL))
_add(["rb/mscf", "bbl/mscf"], UnitDef("rb/Mscf", Kind.GAS_FVF, FT3_PER_BBL / 1000))
_add(["m3/sm3", "rm3/sm3"], UnitDef("m3/Sm3", Kind.GAS_FVF))

# Density -> g/cm3.
_add(["g/cm3", "g/ml"], UnitDef("g/cm3", Kind.DENSITY))
_add(["kg/m3"], UnitDef("kg/m3", Kind.DENSITY, 0.001))
_add(["kg/l", "kg/dm3"], UnitDef("kg/l", Kind.DENSITY))
_add(["lb/ft3", "lbm/ft3"], UnitDef("lb/ft3", Kind.DENSITY, 0.01601846))

# Stock-tank gravity.
_add(["°api", "api"], UnitDef("°API", Kind.API))

# Viscosity -> cP (1 cP = 1 mPa·s).
_add(["cp", "cps", "centipoise", "mpas", "mpa-s", "mpasec"], UnitDef("cP", Kind.VISCOSITY))

# Compressibility -> 1/psi.
_add(["1/psi", "/psi", "psi-1", "psi^-1", "vol/vol/psi", "v/v/psi"],
     UnitDef("1/psi", Kind.COMPRESSIBILITY))
_add(["1/bar", "/bar", "bar-1", "bar^-1", "vol/vol/bar", "v/v/bar"],
     UnitDef("1/bar", Kind.COMPRESSIBILITY, 1 / PSI_PER_BAR))
_add(["1/kpa", "kpa-1"], UnitDef("1/kPa", Kind.COMPRESSIBILITY, 1 / PSI_PER_KPA))
_add(["1/mpa", "mpa-1"], UnitDef("1/MPa", Kind.COMPRESSIBILITY, 1 / (PSI_PER_KPA * 1000)))

# Dimensionless (gas gravity, Z, relative volume).
_add(["", "-", "air=1", "frac", "fraction", "ratio", "v/vsat", "v/vs", "v/vb", "vrel"],
     UnitDef("", Kind.DIMENSIONLESS))

# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------

_CHAR_FIXES = str.maketrans({
    "²": "2", "³": "3", "º": "°", "˚": "°", "·": "", "⋅": "",
    "−": "-", "–": "-", "¹": "1", "⁻": "-",
})


def normalize_unit(raw: str) -> str:
    """Lower-case and strip OCR/print variation, e.g. 'p.s.i.g.' -> 'psig'."""
    s = raw.strip().lower().translate(_CHAR_FIXES)
    s = re.sub(r"\bdeg(?:rees?)?\.?\s*", "°", s)  # "deg F" -> "°f"
    # "SCF per Tank Barrel": a tank barrel is a stock-tank barrel.
    s = re.sub(r"\btank\s*(?:barrels?|bbls?)\b", "stb", s)
    s = re.sub(r"\bbarrels?\b", "bbl", s)
    s = re.sub(r"\bper\b", "/", s)  # "scf per bbl"
    s = re.sub(r"[\s.()\[\]]", "", s)  # spaces, dots, brackets
    s = s.replace("gm/", "g/").replace("gr/", "g/").replace("/cc", "/cm3")
    s = s.replace("bbls", "bbl").replace("cuft", "ft3").replace("cu/ft", "ft3")
    s = s.replace("ps1", "psi")  # OCR: 1 read for i
    if s in {"of", "oc"}:  # degree sign OCR'd as the letter o
        s = "°" + s[1]
    return s


def parse_unit(raw: str | None, expected: Kind | tuple[Kind, ...] | None = None) -> UnitDef | None:
    """Look up a printed unit. Expected kinds are searched first, so the
    same text ("m3/m3") resolves to the kind the property needs. A unit
    with a printed qualifier ("Sm3/Sm3 Resid oil", "°API @ 60°F.") is
    looked up without it, and a basis word becomes the unit's basis.
    Returns None if the unit is not recognised at all."""
    unit = _lookup(normalize_unit(raw or ""), expected)
    if unit is not None or not raw:
        return unit
    q = split_unit_qualifiers(raw)
    if q.core == raw.strip() or not q.core:
        return None
    unit = _lookup(normalize_unit(q.core), expected)
    if unit is not None and q.basis is not None and unit.basis is None:
        unit = replace(unit, basis=q.basis)
    return unit


def _lookup(key: str, expected: Kind | tuple[Kind, ...] | None) -> UnitDef | None:
    order = list(_as_tuple(expected)) + [k for k in Kind if k not in _as_tuple(expected)]
    for kind in order:
        if key in _UNITS[kind]:
            return _UNITS[kind][key]
    return None


# A reference condition printed after the unit: "@ 60°F.", "At 60°F", "at 15 C".
_REF_CONDITION = re.compile(
    r"\s*(?:@|\bat\b)\s*(?P<t>-?\d+(?:\.\d+)?)\s*(?:°|º|deg\.?\s*)?\s*(?P<u>[fc])\b\.?\s*$", re.I)
# A basis word printed after the unit: "Resid oil" (also cut off as "Resid oi"), "STO".
_BASIS_SUFFIX = re.compile(
    r"\s+(?P<w>resid(?:ual)?\.?(?:\s*oil?)?|sto|stb|stock[\s-]*tank(?:\s+oil)?)\.?\s*$", re.I)


@dataclass(frozen=True)
class UnitQualifiers:
    """A printed unit split into the unit itself and what was printed with it."""

    core: str  # the unit, e.g. "°API"
    basis: Basis | None  # from a basis word, e.g. "Resid oil" -> residual oil
    reference: str | None  # the reference-condition text as printed, e.g. "@ 60°F."
    reference_temperature: tuple[float, str] | None  # e.g. (60.0, "°F")


def split_unit_qualifiers(raw: str) -> UnitQualifiers:
    """Split "°API @ 60°F." into "°API" and the reference condition, or
    "m3/Sm3 Resid oi" into "m3/Sm3" and the residual-oil basis."""
    core, basis, ref, ref_t = raw.strip(), None, None, None
    m = _REF_CONDITION.search(core)
    if m:
        ref = m.group(0).strip()
        ref_t = (float(m.group("t")), "°" + m.group("u").upper())
        core = core[:m.start()].strip()
    m = _BASIS_SUFFIX.search(core)
    if m:
        word = m.group("w").lower()
        basis = Basis.RESIDUAL_OIL if word.startswith("resid") else Basis.STOCK_TANK
        core = core[:m.start()].strip()
    return UnitQualifiers(core, basis, ref, ref_t)


# Volume words in a footnote that describes a unit in words.
_VOLUME_WORDS = [
    (re.compile(r"cubic\s+f(?:ee|oo)t|\bcu\.?\s*f(?:ee)?t\b|\bft3\b|\bscf\b|\bcf\b", re.I), "ft3"),
    (re.compile(r"\bbarrels?\b|\bbbls?\b|\bstb\b", re.I), "bbl"),
    (re.compile(r"\bs?m3\b", re.I), "m3"),
]
# (kind, numerator volume, denominator volume) -> unit alias in _UNITS[kind].
_DESCRIBED_UNITS: dict[tuple[Kind, str, str], str] = {
    (Kind.GOR, "ft3", "bbl"): "scf/bbl",
    (Kind.GOR, "m3", "m3"): "m3/m3",
    (Kind.GAS_FVF, "ft3", "ft3"): "ft3/scf",
    (Kind.GAS_FVF, "m3", "m3"): "m3/sm3",
    (Kind.GAS_FVF, "bbl", "ft3"): "rb/scf",
}


def _first_volume(text: str) -> str | None:
    hits = [(m.start(), token) for rx, token in _VOLUME_WORDS if (m := rx.search(text))]
    return min(hits)[1] if hits else None


def unit_from_description(text: str | None, expected: Kind | tuple[Kind, ...]) -> UnitDef | None:
    """The unit a footnote describes in words, e.g. "cubic feet of gas at
    14.7 psia and 60°F per barrel of residual oil" -> scf/bbl, or "m3 gas
    at T and P per standard m3 gas" -> m3/Sm3 for a gas FVF.

    Reads "<volume> ... per <volume>" in each ";"-separated part of the
    text. Returns None if no part describes a unit of an expected kind.
    """
    for part in re.split(r"[;\n]", text or ""):
        per = re.search(r"\bper\b", part, re.I)
        if not per:
            continue
        num, den = _first_volume(part[:per.start()]), _first_volume(part[per.end():])
        for kind in _as_tuple(expected):
            alias = _DESCRIBED_UNITS.get((kind, num, den))
            if alias:
                return _UNITS[kind][alias]
    return None


def _as_tuple(expected: Kind | tuple[Kind, ...] | None) -> tuple[Kind, ...]:
    if expected is None:
        return ()
    return expected if isinstance(expected, tuple) else (expected,)


# --------------------------------------------------------------------------
# Conversion
# --------------------------------------------------------------------------

Problem = Literal["missing", "unrecognized", "wrong_kind", "ambiguous_gauge"]


@dataclass(frozen=True)
class Conversion:
    """Result of convert(). `value` is in FIELD_UNIT[kind] when ok."""

    ok: bool
    value: float | None
    kind: Kind | None
    unit: str | None  # field unit
    problem: Problem | None = None
    parsed: UnitDef | None = None
    flags: tuple[str, ...] = ()

    @property
    def message(self) -> str:
        return {
            None: "ok",
            "missing": "no unit printed",
            "unrecognized": "unit not recognised",
            "wrong_kind": f"unit is a {self.parsed.kind.value if self.parsed else '?'} unit",
            "ambiguous_gauge": "gauge or absolute not stated",
        }[self.problem]


def convert(
    value: float,
    raw_unit: str | None,
    expected: Kind | tuple[Kind, ...],
    assume_gauge: Literal["gauge", "absolute"] | None = None,
    description: str | None = None,
) -> Conversion:
    """Convert a value with its printed unit to field units.

    Args:
        value: the number as printed.
        raw_unit: the unit as printed (None or "" if none).
        expected: kind(s) the property should be in.
        assume_gauge: only used for ambiguous pressure units; the result is
            then flagged "assumed_gauge" or "assumed_absolute".
        description: the value's basis / footnote text. If no unit is
            printed, a unit described there in words is used and the
            result is flagged "unit_from_description".
    """
    kinds = _as_tuple(expected)
    if raw_unit is None or not raw_unit.strip():
        unitless = next((k for k in kinds if k in UNITLESS_OK), None)
        if unitless is not None:
            return Conversion(True, value, unitless, FIELD_UNIT[unitless])
        described = unit_from_description(description, kinds)
        if described is not None:
            return Conversion(True, value * described.scale + described.add, described.kind,
                              FIELD_UNIT[described.kind], None, described, ("unit_from_description",))
        return Conversion(False, None, kinds[0], None, "missing")

    unit = parse_unit(raw_unit, kinds)
    if unit is None:
        return Conversion(False, None, kinds[0], None, "unrecognized")
    if unit.kind not in kinds:
        return Conversion(False, None, unit.kind, None, "wrong_kind", unit)

    add, flags = unit.add, ()
    if unit.ambiguous:
        if assume_gauge is None:
            return Conversion(False, None, unit.kind, None, "ambiguous_gauge", unit)
        add = unit.gauge_add if assume_gauge == "gauge" else 0.0
        flags = (f"assumed_{assume_gauge}",)
    return Conversion(True, value * unit.scale + add, unit.kind, FIELD_UNIT[unit.kind],
                      None, unit, flags)


def units_of_kind(kind: Kind) -> list[UnitDef]:
    """Distinct units of one kind (for 'would another unit make sense?')."""
    seen, out = set(), []
    for u in _UNITS[kind].values():
        if u.canonical not in seen:
            seen.add(u.canonical)
            out.append(u)
    return out


# --------------------------------------------------------------------------
# Oil gravity
# --------------------------------------------------------------------------


def api_to_sg(api: float) -> float:
    """Stock-tank oil specific gravity (60/60 °F) from °API."""
    return 141.5 / (api + 131.5)


def sg_to_api(sg: float) -> float:
    return 141.5 / sg - 131.5


def api_to_density(api: float) -> float:
    """Density in g/cm3 at 60 °F from °API."""
    return api_to_sg(api) * WATER_DENSITY_60F


def density_to_api(density_g_cm3: float) -> float:
    """°API from a stock-tank density at 60 °F, in g/cm3."""
    return sg_to_api(density_g_cm3 / WATER_DENSITY_60F)


# --------------------------------------------------------------------------
# Reference basis of Rs and Bo
# --------------------------------------------------------------------------

# Which basis each test type's Rs and Bo are reported on.
EXPECTED_BASIS: dict[TestType, Basis] = {
    TestType.DL: Basis.RESIDUAL_OIL,
    TestType.SEPARATOR: Basis.STOCK_TANK,
    TestType.FLASH: Basis.STOCK_TANK,
    TestType.CORRECTED_TO_SEPARATOR: Basis.STOCK_TANK,
}
BASIS_PROPERTIES = {PVTProperty.SOLUTION_GOR, PVTProperty.OIL_FVF}

# "Resid" also catches the cut-off "Resid oi" of the 34/10-7 summary. "Sm3"
# is not a stock-tank word (see the Sm3 note in the unit table).
_RESIDUAL = re.compile(r"\bresid", re.I)
_STOCK_TANK = re.compile(r"stock[\s-]*tank|\bstb\b|\bsto\b", re.I)


@dataclass(frozen=True)
class BasisCheck:
    expected: Basis | None  # from the test type
    stated: Basis | None  # from the unit and the basis text
    conflict: bool  # expected and stated disagree
    unclear: bool  # the unit/text state both bases


def reference_basis(
    prop: PVTProperty, test_type: TestType, raw_unit: str | None, basis_text: str | None
) -> BasisCheck:
    """Compare the basis a value should have with the basis it states.

    Only Rs and Bo carry a basis; other properties return an empty check.
    """
    if prop not in BASIS_PROPERTIES:
        return BasisCheck(None, None, False, False)
    expected = EXPECTED_BASIS.get(test_type)

    stated: set[Basis] = set()
    unit = parse_unit(raw_unit, PROPERTY_KINDS[prop]) if raw_unit else None
    if unit is not None and unit.basis is not None:
        stated.add(unit.basis)
    text = basis_text or ""
    if _RESIDUAL.search(text):
        stated.add(Basis.RESIDUAL_OIL)
    if _STOCK_TANK.search(text):
        stated.add(Basis.STOCK_TANK)

    unclear = len(stated) > 1
    single = next(iter(stated)) if len(stated) == 1 else None
    conflict = bool(expected and stated and expected not in stated) or (
        unclear and expected is not None)
    return BasisCheck(expected, single, conflict, unclear)
