"""
Itoro's labeling conventions, applied to the double-read review rows.

The conventions are Itoro's decisions; data/labels/CONVENTIONS.md is the
authority and this module applies them. prefill(c) looks at every review
item of a labeling.Comparison and, where a convention settles it, returns
the answer that convention gives, the convention's name and a short note.
compare_labels.py writes these into the review sheet (green rows, column
resolved_by). Itoro can overrule any of them in the sheet.

Every check uses only what the two readers recorded: unit, conditions,
basis, raw snippet and table label. Nothing reads the page, and a row that
no convention clearly settles is left blank for Itoro.

Conventions (names as in CONVENTIONS.md):
    units_as_printed                unit exactly as printed, descriptors like
                                    V/Vb and air=1 included; a reference
                                    condition moves to temperature/basis
    conditions_printed_only         a pressure/temperature only if printed with
                                    the value or in its table heading
    reservoir_temperature_explicit  only a value the report calls reservoir
                                    temperature; a title "AT 72.8 C" is the
                                    test temperature of that table's values
    separator_volume_factor_not_bo  the separator volume factor is not Bo
    footnote_bubble_point           a footnote restating the measured
                                    saturation pressure is merged into it
    rule_flag_keep                  agreed values with a rule flag are kept
                                    unless the flag is about the reading
    reservoir_conditions_unknown    reservoir temperature and pressure always
                                    have test_type UNKNOWN; the scorer ignores
                                    their test_type
    residual_oil_is_oil_density     DL residual oil is oil_density (°API
                                    allowed), basis "residual oil"

Most conventions settle review rows (prefill). reservoir_conditions_unknown
and residual_oil_is_oil_density also apply to agreed values, which have no row: finalize_labels.py runs
apply_record_conventions() on the final record.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from pvt_agent.labeling import Comparison, Item, Prefill, normalize_unit_text, values_agree
from pvt_agent.schema import ExtractionRecord, LabelSource, PVTValue, Quantity
from pvt_agent.schema import PVTProperty as P
from pvt_agent.schema import TestType as TT  # noqa: N814
from pvt_agent.validation.units import Kind, convert, split_unit_qualifiers

CONVENTIONS: dict[str, str] = {
    "units_as_printed": "unit exactly as printed in the column header or footnote, including "
                        "descriptors like V/Vb and air=1; a reference condition printed with the "
                        "unit goes to temperature (gravity, density) or basis (Rs, Bo)",
    "conditions_printed_only": "attach a pressure or temperature only if it is printed with the "
                               "value or in its table/column heading",
    "reservoir_temperature_explicit": "label reservoir_temperature only where the report calls it "
                                      "reservoir temperature; a table title temperature belongs "
                                      "in that table's values",
    "separator_volume_factor_not_bo": "the separator volume factor (bbl separator oil per STB) is "
                                      "not oil_fvf unless labeled formation volume factor",
    "footnote_bubble_point": "a footnote restating the measured saturation pressure: keep the main "
                             "table's value, footnote page in also_on_pages",
    "rule_flag_keep": "agreed values with a rule flag are kept unless the flag points to a "
                      "reading problem",
    "reservoir_conditions_unknown": "reservoir_temperature and reservoir_pressure always have "
                                    "test_type UNKNOWN; the scorer ignores their test_type",
    "residual_oil_is_oil_density": "DL residual oil gravity/density is oil_density (°API "
                                   "allowed), basis 'residual oil', not stock_tank_api_or_density",
    # The ones below state how the finalized labels already read; no review
    # row depends on them. They are here so the list matches CONVENTIONS.md.
    "column_symbols_not_units": "a column symbol naming the quantity (Bod, Rsd, Bg, Z, V/Vsat) "
                                "is not a unit; the units row or a footnote gives the unit",
    "test_types": "general test-type rules (single-stage flash = FLASH, field measurement = DST, "
                  "summary values naming no test = UNKNOWN, ...); see CONVENTIONS.md",
    "separator_stage_conditions": "separator values carry their stage pressure and temperature; "
                                  "stock-tank gravity and Bofb the first-stage pressure",
    "dl_relative_total_volume": "relative_volume is CCE only; DL relative total volume is not "
                                "a target",
    "cce_compressibility": "compressibility from a CCE / pressure-volume / volumetric-data table "
                           "is CCE",
    "wireline_samples_not_dst": "RFT/MDT/FMT samples are not DST: the lab test's type, UNKNOWN "
                                "for an ambient saturation check",
}

# Reservoir conditions describe the reservoir, not the result of a lab
# test, so where a report prints them (well data, DST summary, title page)
# says nothing about what they are.
RESERVOIR_CONDITIONS = frozenset({P.RESERVOIR_TEMPERATURE, P.RESERVOIR_PRESSURE})
# The evaluation scorer matches these properties without comparing test_type.
SCORER_IGNORES_TEST_TYPE = RESERVOIR_CONDITIONS


def apply_record_conventions(record: ExtractionRecord) -> tuple[ExtractionRecord, dict[str, int]]:
    """Conventions that apply to every final value, not only review rows:

    - reservoir_conditions_unknown: reservoir conditions get test_type UNKNOWN;
    - residual_oil_is_oil_density: a DL residual-oil gravity or density is
      oil_density (°API allowed) with basis "residual oil", never
      stock_tank_api_or_density (residual oil is not stock-tank oil).

    Returns the record and the number of values each convention changed. A
    changed value is adjudicated_by_itoro, since a field differs from what
    the readers wrote.
    """
    values, counts = [], {"reservoir_conditions_unknown": 0, "residual_oil_is_oil_density": 0}
    for v in record.values:
        update: dict = {}
        if v.property in RESERVOIR_CONDITIONS and v.test_type != TT.UNKNOWN:
            update["test_type"] = TT.UNKNOWN
            counts["reservoir_conditions_unknown"] += 1
        if v.property == P.STOCK_TANK_API_OR_DENSITY and v.test_type == TT.DL:
            update.update(property=P.OIL_DENSITY, basis="residual oil")
            counts["residual_oil_is_oil_density"] += 1
        if update:
            v = v.model_copy(update={**update, "label_source": LabelSource.ADJUDICATED_BY_ITORO})
        values.append(v)
    return record.model_copy(update={"values": values}), counts

# Rule findings that are about physics or the report's own conventions, not
# about how a number was read: an agreed value with only these is kept.
# R2/R3/R4/R7 say "this number looks wrong", R9/R10 can mean a labeling
# mistake, and an unrecognised unit can be a misread: those stay for Itoro.
_NOT_READING = (
    re.compile(r"^R1 warn: .*does not say gauge or absolute"),
    re.compile(r"^R[568] "),
)

# The properties whose printed reference temperature is a measurement
# condition (gravity / density at 60 °F); for the rest (Rs, Bo) it states
# the standard conditions of the volumes and goes to basis.
_REFERENCE_IN_TEMPERATURE = {P.STOCK_TANK_API_OR_DENSITY, P.OIL_DENSITY}
_PRESSURE_PROPERTIES = {P.BUBBLE_POINT_PRESSURE, P.RESERVOIR_PRESSURE}


def prefill(c: Comparison) -> dict[int, Prefill]:
    """Pre-filled answers, by item_id, for the review rows a convention settles."""
    out = {}
    for it in c.items:
        got = _settle(c, it)
        if got is not None:
            answer, names, note = got
            out[it.item_id] = Prefill(answer, "resolved by convention: " + ", ".join(names), note)
    return out


def _settle(c: Comparison, it: Item) -> tuple[str, list[str], str | None] | None:
    va = c.a.values[it.a] if it.a is not None else None
    vb = c.b.values[it.b] if it.b is not None else None
    if it.kind == "unit_disagreement":
        return _unit_row(va, vb)
    if it.kind == "condition_disagreement":
        return _condition_row(va, vb)
    if it.kind in ("only_a", "only_b"):
        v, other = (va, c.b) if it.kind == "only_a" else (vb, c.a)
        return _only_row(v, other.values, c.a.values, c.b.values)
    if it.kind == "rule_flag":
        if it.rules and all(any(rx.match(r) for rx in _NOT_READING) for r in it.rules):
            return "keep", ["rule_flag_keep"], "flag is about physics or the report's units, not the reading"
    return None


# --------------------------------------------------------------------------
# Printed text helpers
# --------------------------------------------------------------------------


def _printed_text(*values: PVTValue | None) -> str:
    """What the readers copied from the page: raw snippets and table labels."""
    parts = []
    for v in values:
        if v is not None:
            parts += [v.provenance.raw_snippet, v.provenance.table_label or ""]
    return " | ".join(parts)


def _squash(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _appears(needle: str, haystack: str) -> bool:
    return _squash(needle) in _squash(haystack)


def _number_printed(x: float, text: str) -> bool:
    """True if the number x is printed in text (237 matches "237" and "237.0")."""
    s = f"{x:g}"
    whole, _, frac = s.partition(".")
    tail = rf"\.{frac}0*" if frac else r"(?:\.0+)?"
    return re.search(rf"(?<![\d.]){re.escape(whole)}{tail}(?![\d])", text) is not None


def _same_quantity(a: Quantity | None, b: Quantity | None) -> bool:
    if a is None or b is None:
        return a is b
    return values_agree(a.value, b.value) and normalize_unit_text(a.unit) == normalize_unit_text(b.unit)


def _temp_f(q: Quantity | None) -> float | None:
    if q is None:
        return None
    conv = convert(q.value, q.unit, Kind.TEMPERATURE)
    return conv.value if conv.ok else None


# --------------------------------------------------------------------------
# units_as_printed
# --------------------------------------------------------------------------


def _printed_unit(va: PVTValue, vb: PVTValue) -> tuple[str | None, tuple[float, str] | None] | None:
    """The unit as printed under units_as_printed, and a reference
    temperature printed inside it, or None if the readings don't settle it.

    - "°API @ 60°F." -> unit "°API", reference (60, "°F").
    - One reader None, the other "V/Vb": V/Vb, if the first reader's basis
      or the printed text shows it too (both readers saw it).
    - "m3/Sm3" vs "m3/Sm3 Resid oi": the longer one, if it is printed
      verbatim in a raw snippet.
    """
    ua, ub = va.unit_as_printed, vb.unit_as_printed
    for u in (ua, ub):
        q = split_unit_qualifiers(u) if u else None
        if q is not None and q.reference_temperature is not None:
            return q.core, q.reference_temperature
    printed = _printed_text(va, vb)
    if (ua is None) != (ub is None):
        unit, other = (ub, va) if ua is None else (ua, vb)
        if _appears(unit, (other.basis or "") + " | " + printed):
            return unit, None
        return None
    if ua and ub:
        short, long_ = sorted((ua, ub), key=len)
        if _squash(long_).startswith(_squash(short)) and _appears(long_, printed):
            return long_, None
    return None


def _unit_changes(target: PVTValue, unit: str | None, ref: tuple[float, str] | None,
                  set_unit: bool) -> list[str]:
    """Field changes that give `target` the printed unit and move the
    reference condition to temperature or basis."""
    changes = []
    if set_unit and normalize_unit_text(target.unit_as_printed) != normalize_unit_text(unit):
        changes.append(f"unit={unit if unit else 'none'}")
    if ref is not None:
        t, tu = ref
        if target.property in _REFERENCE_IN_TEMPERATURE:
            if _temp_f(target.temperature) != _temp_f(Quantity(value=t, unit=tu)):
                changes.append(f"temperature={t:g} {tu}")
        elif not _number_printed(t, target.basis or ""):
            changes.append(f"basis={'; '.join(filter(None, [target.basis, f'at {t:g} {tu}']))}")
    return changes


def _unit_row(va: PVTValue, vb: PVTValue) -> tuple[str, list[str], str | None] | None:
    got = _printed_unit(va, vb)
    if got is None:
        return None
    unit, ref = got
    # finalize keeps Reader A's fields with the chosen reader's unit.
    if normalize_unit_text(unit) == normalize_unit_text(va.unit_as_printed):
        base, extra = "a", []
    elif normalize_unit_text(unit) == normalize_unit_text(vb.unit_as_printed):
        base, extra = "b", []
    else:
        base, extra = "a", [f"unit={unit}"]
    changes = extra + _unit_changes(va.model_copy(update={"unit_as_printed": unit}), unit, ref,
                                    set_unit=False)
    note = "reference condition printed in the unit moved out of it" if ref else None
    return "; ".join([base, *changes]), ["units_as_printed"], note


# --------------------------------------------------------------------------
# conditions_printed_only
# --------------------------------------------------------------------------


def _condition_row(va: PVTValue, vb: PVTValue) -> tuple[str, list[str], str | None] | None:
    if va.test_type != vb.test_type:
        if va.property in RESERVOIR_CONDITIONS and TT.UNKNOWN in (va.test_type, vb.test_type) \
                and _same_quantity(va.pressure, vb.pressure) \
                and _same_quantity(va.temperature, vb.temperature):
            base = "a" if va.test_type == TT.UNKNOWN else "b"
            return base, ["reservoir_conditions_unknown"], "reservoir conditions are test_type UNKNOWN"
        return None  # a test-type question, not a printed-condition one
    printed = _printed_text(va, vb)
    picks, why = set(), []
    for name in ("pressure", "temperature"):
        qa, qb = getattr(va, name), getattr(vb, name)
        if _same_quantity(qa, qb):
            continue
        if qa is not None and qb is not None:
            return None  # both attach one, differently
        has, lacks = ("a", "b") if qa is not None else ("b", "a")
        q = qa or qb
        if name == "pressure" and va.property in _PRESSURE_PROPERTIES and values_agree(q.value, va.value):
            picks.add(lacks)  # a bubble-point pressure is not a condition of itself
            why.append(f"the {q.value:g} {q.unit} is the value itself, not a condition")
        elif _number_printed(q.value, printed):
            picks.add(has)
            why.append(f"{name} {q.value:g} {q.unit} is printed with the value")
        else:
            picks.add(lacks)
            why.append(f"{name} {q.value:g} {q.unit} is not printed with the value or its heading")
    if len(picks) != 1:
        return None
    base = picks.pop()
    chosen = va if base == "a" else vb
    names = ["conditions_printed_only"]
    changes: list[str] = []
    if normalize_unit_text(va.unit_as_printed) != normalize_unit_text(vb.unit_as_printed):
        got = _printed_unit(va, vb)
        if got is None:
            return None
        changes = _unit_changes(chosen, got[0], got[1], set_unit=True)
        if changes:
            names.append("units_as_printed")
    return "; ".join([base, *changes]), names, "; ".join(why)


# --------------------------------------------------------------------------
# Values only one reader found
# --------------------------------------------------------------------------


def _only_row(v: PVTValue, other: list[PVTValue], a_values: list[PVTValue],
              b_values: list[PVTValue]) -> tuple[str, list[str], str | None] | None:
    if v.property == P.RESERVOIR_TEMPERATURE:
        return _reservoir_temperature(v, other, a_values)
    text = " | ".join(filter(None, [v.basis, v.provenance.raw_snippet, v.provenance.table_label]))
    if (v.property == P.OIL_FVF and v.test_type == TT.SEPARATOR
            and re.search(r"separator\s+volume\s+factor", text, re.I)
            and not re.search(r"formation\s+volume\s+factor", text, re.I)):
        return "drop", ["separator_volume_factor_not_bo"], "separator volume factor, not Bo"
    if v.property == P.BUBBLE_POINT_PRESSURE and _from_footnote(v):
        page = _measured_pb_page(v, a_values, b_values)
        if page is not None:
            return (f"merge p.{page}", ["footnote_bubble_point"],
                    f"footnote restates the {v.value:g} {v.unit_as_printed} measured on p.{page}")
    return None


def _from_footnote(v: PVTValue) -> bool:
    return bool(re.match(r"^\s*\(\d+\)", v.provenance.raw_snippet)
                or re.search(r"\bfootnote\b", v.basis or "", re.I))


def _measured_pb_page(v: PVTValue, a_values: list[PVTValue], b_values: list[PVTValue]) -> int | None:
    """Page of the measured saturation pressure this footnote restates:
    a page where both readers label the same Pb as CCE, else one reader
    does, else any page with it; the lowest such page."""

    def pages(values: Iterable[PVTValue], cce: bool) -> set[int]:
        return {w.provenance.page for w in values
                if w.property == P.BUBBLE_POINT_PRESSURE and w.provenance.page != v.provenance.page
                and values_agree(w.value, v.value)
                and normalize_unit_text(w.unit_as_printed) == normalize_unit_text(v.unit_as_printed)
                and (w.test_type == TT.CCE or not cce)}

    for found in (pages(a_values, True) & pages(b_values, True),
                  pages(a_values, True) | pages(b_values, True),
                  pages(a_values, False) | pages(b_values, False)):
        if found:
            return min(found)
    return None


def _reservoir_temperature(v: PVTValue, other: list[PVTValue],
                           a_values: list[PVTValue]) -> tuple[str, list[str], str | None] | None:
    name = ["reservoir_temperature_explicit"]
    page = v.provenance.page
    text = v.provenance.raw_snippet + " | " + (v.provenance.table_label or "")
    if re.search(r"reservoir\s+temp", text, re.I):
        dup = any(w.property == P.RESERVOIR_TEMPERATURE and w.provenance.page == page
                  and values_agree(w.value, v.value) for w in other)
        if dup:
            return "drop", name, f"already labeled from the other reader's reading of p.{page}"
        return "keep", name, "the report calls it reservoir temperature"
    # A table title "... AT 72.8 C" is the test temperature: it belongs in
    # the temperature of that table's values, which must already carry it.
    title = re.search(rf"\bat\s+{re.escape(f'{v.value:g}')}(?:\.0+)?\s*°?\s*[FC]\b\.?\s*$",
                      v.provenance.raw_snippet, re.I)
    if title:
        t = _temp_f(Quantity(value=v.value, unit=v.unit_as_printed or "?"))
        # Rows with their own printed temperature (the DL residual-oil row
        # "* at 15 C") are fine; a value with no temperature at all is not.
        table = [w for w in a_values if w.provenance.page == page
                 and w.property != P.RESERVOIR_TEMPERATURE]
        temps = [_temp_f(w.temperature) for w in table]
        carry = sum(1 for x in temps if t is not None and x is not None and abs(x - t) <= 0.5)
        if not table or None in temps or carry * 2 < len(table):
            return None  # the table's values don't carry it: Itoro decides
        rest = len(table) - carry
        others = f" ({rest} print their own temperature)" if rest else ""
        return "drop", name, (f"table title gives the test temperature; {carry} of {len(table)} "
                              f"Reader A values on p.{page} carry it{others}")
    return "drop", name, "not called reservoir temperature in the report"
