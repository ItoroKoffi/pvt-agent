"""
Error injection: copies of a record with one realistic extraction error.

Each injector takes a record, returns (perturbed copy, Injection), and
never modifies its input. `Injection.expected_rule` names the rule meant
to catch the error, so the evaluation can measure anomaly detection:
inject into clean (or hand-labeled) records, run the rules, and check
that the expected rule fires.

Targets are chosen automatically (e.g. "a mid-table DL Rs") so the same
injectors work on any record that has the needed values. Pass explicit
indices to choose your own.

    unit_swap                 Rs and Bo units swapped in one DL row      -> R1
    gauge_absolute_mixup      bubble point relabelled psig <-> psia      -> R1
    decimal_shift             one DL value multiplied by 10              -> R7
    broken_dl_trend           two adjacent DL Bo values swapped          -> R3
    dl_corrected_mixup        corrected-to-separator rows labelled DL    -> R10
    conflicting_duplicate     a second bubble point, 8% different        -> R9

Single-value corruptors (VALUE_CORRUPTORS, used by eval.perturb_eval on
the extractor's candidates as they come back) change one value and return
None when the value has nothing for them to change:

    decimal_shift             the number x10 or /10
    digit_swap                two adjacent, different digits swapped (0.767 -> 0.776)
    unit_swap                 the unit of another property read on the same page
    gauge_absolute_mixup      psig <-> psia (barg <-> bara) on the value or its row pressure
    dl_corrected_mixup        DL <-> CORRECTED_TO_SEPARATOR
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass

from pvt_agent.schema import ExtractionRecord, PVTValue
from pvt_agent.schema import PVTProperty as P
from pvt_agent.schema import TestType as TT  # noqa: N814


class InjectionError(ValueError):
    """The record has no suitable target for this injection."""


@dataclass(frozen=True)
class Injection:
    """What was changed, and which rule should notice."""

    name: str
    expected_rule: str
    values: tuple[int, ...]  # indices in the PERTURBED record
    description: str


Injector = Callable[..., tuple[ExtractionRecord, Injection]]


# -- helpers ------------------------------------------------------------------


def _copy(record: ExtractionRecord) -> ExtractionRecord:
    return record.model_copy(deep=True)


def _dl_rows(record: ExtractionRecord, prop: P) -> list[int]:
    """DL values of one property with a pressure, highest pressure first.
    (Sorted by the printed number; the injectors only need the order.)"""
    rows = [i for i, v in enumerate(record.values)
            if v.property == prop and v.test_type == TT.DL and v.pressure is not None]
    return sorted(rows, key=lambda i: -record.values[i].pressure.value)


def _middle(rows: list[int], what: str) -> int:
    if len(rows) < 3:
        raise InjectionError(f"need at least 3 {what} rows")
    return rows[len(rows) // 2]


def _replace(record: ExtractionRecord, i: int, **changes) -> None:
    record.values[i] = record.values[i].model_copy(update=changes)


# -- injectors ------------------------------------------------------------------


def unit_swap(record: ExtractionRecord, i: int | None = None, j: int | None = None):
    """Swap the units of a DL Rs and the DL Bo at the same pressure.

    Models a column-header mix-up when reading a table.
    """
    rec = _copy(record)
    if i is None or j is None:
        rs = _middle(_dl_rows(rec, P.SOLUTION_GOR), "DL Rs")
        p = rec.values[rs].pressure
        bo = next((k for k in _dl_rows(rec, P.OIL_FVF) if rec.values[k].pressure == p), None)
        if bo is None:
            raise InjectionError("no DL Bo at the same pressure as the DL Rs")
        i, j = rs, bo
    ui, uj = rec.values[i].unit_as_printed, rec.values[j].unit_as_printed
    _replace(rec, i, unit_as_printed=uj)
    _replace(rec, j, unit_as_printed=ui)
    return rec, Injection("unit_swap", "R1", (i, j), f"swapped units {ui!r} and {uj!r}")


def gauge_absolute_mixup(record: ExtractionRecord, i: int | None = None):
    """Relabel a bubble point's unit psig <-> psia without changing the number.

    Models reading a gauge pressure as absolute (or the reverse).
    """
    rec = _copy(record)
    swap = {"psig": "psia", "psia": "psig", "barg": "bara", "bara": "barg"}
    if i is None:
        i = next((k for k, v in enumerate(rec.values)
                  if v.property == P.BUBBLE_POINT_PRESSURE and v.test_type in (TT.CCE, TT.DL)
                  and (v.unit_as_printed or "").lower() in swap), None)
        if i is None:
            raise InjectionError("no CCE/DL bubble point in psig/psia/barg/bara")
    old = rec.values[i].unit_as_printed or ""
    new = swap[old.lower()]
    _replace(rec, i, unit_as_printed=new)
    return rec, Injection("gauge_absolute_mixup", "R1", (i,), f"bubble point unit {old} -> {new}")


def decimal_shift(record: ExtractionRecord, i: int | None = None, factor: float = 10.0):
    """Multiply one value by `factor` (a misplaced decimal point)."""
    rec = _copy(record)
    if i is None:
        i = _middle(_dl_rows(rec, P.SOLUTION_GOR), "DL Rs")
    old = rec.values[i].value
    _replace(rec, i, value=old * factor)
    return rec, Injection("decimal_shift", "R7", (i,), f"{old:g} -> {old * factor:g}")


def broken_dl_trend(record: ExtractionRecord, prop: P = P.OIL_FVF, k: int | None = None):
    """Swap the values of two adjacent DL rows (rows k and k+1 of the column)."""
    rec = _copy(record)
    rows = _dl_rows(rec, prop)
    if len(rows) < 3:
        raise InjectionError(f"need at least 3 DL {prop.value} rows")
    k = len(rows) // 2 - 1 if k is None else k
    a, b = rows[k], rows[k + 1]
    va, vb = rec.values[a].value, rec.values[b].value
    _replace(rec, a, value=vb)
    _replace(rec, b, value=va)
    return rec, Injection("broken_dl_trend", "R3", (a, b), f"swapped DL {prop.value} {va:g} <-> {vb:g}")


def dl_corrected_mixup(record: ExtractionRecord):
    """Label the corrected-to-separator values as DL, keeping their units and
    basis text. Models reading the corrected table as the DL table."""
    rec = _copy(record)
    idx = tuple(k for k, v in enumerate(rec.values) if v.test_type == TT.CORRECTED_TO_SEPARATOR)
    if not idx:
        raise InjectionError("no CORRECTED_TO_SEPARATOR values")
    for k in idx:
        _replace(rec, k, test_type=TT.DL)
    return rec, Injection("dl_corrected_mixup", "R10", idx,
                          f"{len(idx)} corrected values relabelled DL")


def conflicting_duplicate(record: ExtractionRecord, i: int | None = None, rel_change: float = 0.08):
    """Append a second copy of a value, `rel_change` different, from another
    page. Models two readings of the same quantity that disagree."""
    rec = _copy(record)
    if i is None:
        i = next((k for k, v in enumerate(rec.values)
                  if v.property == P.BUBBLE_POINT_PRESSURE and v.test_type == TT.CCE), None)
        if i is None:
            raise InjectionError("no CCE bubble point to duplicate")
    src: PVTValue = rec.values[i]
    prov = src.provenance.model_copy(update={"page": src.provenance.page + 1,
                                             "raw_snippet": f"{src.value * (1 + rel_change):g}"})
    rec.values.append(src.model_copy(update={"value": src.value * (1 + rel_change),
                                             "provenance": prov}))
    j = len(rec.values) - 1
    return rec, Injection("conflicting_duplicate", "R9", (i, j),
                          f"added {src.property.value} {src.value * (1 + rel_change):g} "
                          f"next to {src.value:g}")


# -- single-value corruptors ------------------------------------------------------

GAUGE_SWAP = {"psig": "psia", "psia": "psig", "barg": "bara", "bara": "barg"}


def corrupt_decimal_shift(v: PVTValue, rng: random.Random, page_values: list[PVTValue]):
    """The number x10 or /10 (a misplaced decimal point)."""
    if not v.value:
        return None
    factor = rng.choice([10.0, 0.1])
    return v.model_copy(update={"value": v.value * factor}), f"{v.value:g} -> {v.value * factor:g}"


def corrupt_digit_swap(v: PVTValue, rng: random.Random, page_values: list[PVTValue]):
    """Two adjacent, different digits of the printed number swapped."""
    if v.value is None:
        return None
    text = f"{v.value:g}"
    if "e" in text:
        return None
    first = next(i for i, ch in enumerate(text) if ch.isdigit())
    # A zero swapped into the leading place (600 -> 060) is a decimal
    # shift, which has its own corruptor; don't make one here.
    spots = [i for i in range(len(text) - 1)
             if text[i].isdigit() and text[i + 1].isdigit() and text[i] != text[i + 1]
             and not (i == first and text[i + 1] == "0")]
    if not spots:
        return None
    i = rng.choice(spots)
    new = text[:i] + text[i + 1] + text[i] + text[i + 2:]
    return v.model_copy(update={"value": float(new)}), f"{text} -> {new}"


def corrupt_unit_swap(v: PVTValue, rng: random.Random, page_values: list[PVTValue]):
    """The unit of another property on the same page (a column-header mix-up)."""
    if not v.unit_as_printed:
        return None
    others = sorted({o.unit_as_printed for o in page_values if o.property != v.property
                     and o.unit_as_printed and o.unit_as_printed != v.unit_as_printed})
    if not others:
        return None
    unit = rng.choice(others)
    return v.model_copy(update={"unit_as_printed": unit}), f"unit {v.unit_as_printed} -> {unit}"


def corrupt_gauge_absolute_mixup(v: PVTValue, rng: random.Random, page_values: list[PVTValue]):
    """psig <-> psia on the value's own unit or, failing that, its row pressure."""
    unit = (v.unit_as_printed or "").lower()
    if unit in GAUGE_SWAP:
        return (v.model_copy(update={"unit_as_printed": GAUGE_SWAP[unit]}),
                f"unit {v.unit_as_printed} -> {GAUGE_SWAP[unit]}")
    if v.pressure and v.pressure.unit.lower() in GAUGE_SWAP:
        new = GAUGE_SWAP[v.pressure.unit.lower()]
        return (v.model_copy(update={"pressure": v.pressure.model_copy(update={"unit": new})}),
                f"row pressure unit {v.pressure.unit} -> {new}")
    return None


def corrupt_dl_corrected_mixup(v: PVTValue, rng: random.Random, page_values: list[PVTValue]):
    """DL <-> CORRECTED_TO_SEPARATOR (the DL table read as the corrected one, or back)."""
    swap = {TT.DL: TT.CORRECTED_TO_SEPARATOR, TT.CORRECTED_TO_SEPARATOR: TT.DL}
    if v.test_type not in swap:
        return None
    return (v.model_copy(update={"test_type": swap[v.test_type]}),
            f"test type {v.test_type.value} -> {swap[v.test_type].value}")


ValueCorruptor = Callable[[PVTValue, random.Random, list[PVTValue]], tuple[PVTValue, str] | None]

VALUE_CORRUPTORS: dict[str, ValueCorruptor] = {
    "decimal_shift": corrupt_decimal_shift,
    "digit_swap": corrupt_digit_swap,
    "unit_swap": corrupt_unit_swap,
    "gauge_absolute_mixup": corrupt_gauge_absolute_mixup,
    "dl_corrected_mixup": corrupt_dl_corrected_mixup,
}


INJECTORS: dict[str, Injector] = {
    "unit_swap": unit_swap,
    "gauge_absolute_mixup": gauge_absolute_mixup,
    "decimal_shift": decimal_shift,
    "broken_dl_trend": broken_dl_trend,
    "dl_corrected_mixup": dl_corrected_mixup,
    "conflicting_duplicate": conflicting_duplicate,
}
