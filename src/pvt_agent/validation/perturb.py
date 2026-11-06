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
"""

from __future__ import annotations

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


INJECTORS: dict[str, Injector] = {
    "unit_swap": unit_swap,
    "gauge_absolute_mixup": gauge_absolute_mixup,
    "decimal_shift": decimal_shift,
    "broken_dl_trend": broken_dl_trend,
    "dl_corrected_mixup": dl_corrected_mixup,
    "conflicting_duplicate": conflicting_duplicate,
}
