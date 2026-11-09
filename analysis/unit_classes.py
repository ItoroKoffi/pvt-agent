"""
Post-hoc unit comparison: is a unit difference only spelling, a different
but convertible unit, a wrong unit, or a missing one?

Analysis only. The frozen unit parser (pvt_agent.validation.units) is used
as is; POST_HOC_SPELLINGS adds the spellings it doesn't know that the final
runs met, so this analysis can tell spelling from substance. The list is
not used by the agent, the rules or the scorer, and was written after the
final evaluation from the units seen in its records (so a match through it
is marked as such).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from pvt_agent.schema import PVTProperty
from pvt_agent.validation.units import PROPERTY_KINDS, Kind, UnitDef, normalize_unit, parse_unit

# normalized text (validation.units.normalize_unit) -> a spelling the parser knows
POST_HOC_SPELLINGS: list[tuple[str, str]] = [
    (r"^gms/", "g/"),                      # "Gms/Cc"
    (r"centipoises$", "centipoise"),       # "CENTIPOISES"
    (r"^mpa:s$", "mpas"),                  # "mPa:s"
    (r"stdft3", "scf"),                    # "Std cu ft"
    (r"stdbbl", "stb"),                    # "Std bbl"
    (r"^air=1000$", "air=1"),              # "air= 1.000"
    (r"^v/vpb$", "v/vb"),                  # "V/VPb" (relative volume symbol)
]

# Classes, in the order the analysis reports them.
SPELLING = "a. same unit, spelled differently"
CONVERTIBLE = "b. convertible, but a different unit"
WRONG = "c. wrong unit"
MISSING = "d. missing (the label has a unit)"
EXTRA = "e. unit text where the label has none"
UNPARSED = "f. label unit not a parseable unit"
CLASSES = [SPELLING, CONVERTIBLE, WRONG, MISSING, EXTRA, UNPARSED]


@dataclass
class Parsed:
    """A printed unit as the analysis reads it."""

    text: str | None
    unit: UnitDef | None
    post_hoc: bool  # recognised only through POST_HOC_SPELLINGS


def parse(text: str | None, prop: PVTProperty) -> Parsed:
    """The unit, first with the frozen parser, then with the post-hoc spellings."""
    return parse_kinds(text, PROPERTY_KINDS[prop])


def parse_kinds(text: str | None, kinds: Kind | tuple[Kind, ...]) -> Parsed:
    """As parse, for a unit of the given kind(s) (e.g. a condition pressure)."""
    if not text:
        return Parsed(text, None, False)
    unit = parse_unit(text, kinds)
    if unit is not None:
        return Parsed(text, unit, False)
    key = normalize_unit(text)
    for pattern, repl in POST_HOC_SPELLINGS:
        key = re.sub(pattern, repl, key)
    unit = parse_unit(key, kinds)
    return Parsed(text, unit, unit is not None)


def frozen_parser_knows(text: str | None, prop: PVTProperty) -> bool:
    return bool(text) and parse_unit(text, PROPERTY_KINDS[prop]) is not None


def same_unit(a: UnitDef, b: UnitDef) -> bool:
    """Same physical unit: same kind and the same conversion to field units.
    A basis word ("Residual Oil", ".../STB") is not part of the unit."""
    return (a.kind == b.kind and abs(a.scale - b.scale) < 1e-9 and abs(a.add - b.add) < 1e-9
            and a.gauge == b.gauge)


def classify(label_unit: str | None, pred_unit: str | None, prop: PVTProperty) -> tuple[str, str]:
    """(class, detail) of a unit mismatch between a label and a prediction."""
    if not label_unit and pred_unit:
        return EXTRA, "column symbol or unit where the page prints none"
    if label_unit and not pred_unit:
        return MISSING, ""
    g, p = parse(label_unit, prop), parse(pred_unit, prop)
    if g.unit is None:
        return UNPARSED, "label unit is a phrase (e.g. a basis), not a unit"
    if p.unit is None:
        return WRONG, "predicted text is not a unit of this property"
    if same_unit(g.unit, p.unit):
        detail = "basis words dropped" if g.unit.basis != p.unit.basis else "typography"
        if g.post_hoc or p.post_hoc:
            detail += "; a spelling the frozen parser doesn't know"
        return SPELLING, detail
    if g.unit.kind == p.unit.kind:
        return CONVERTIBLE, f"{g.unit.canonical} vs {p.unit.canonical}"
    return WRONG, f"{g.unit.kind.value} vs {p.unit.kind.value}"
