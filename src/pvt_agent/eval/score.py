"""
Score an extracted ExtractionRecord against a label file.

Matching. A predicted value can match a labeled (gold) value if both have
the same property, the same test type and the same pressure. The test type
is ignored for reservoir conditions (label_conventions.SCORER_IGNORES_TEST_TYPE):
where a report prints the reservoir temperature says nothing about what it
is. Pressures are compared in psia after unit conversion, so "237 Barg"
matches "3452 psig". Pressure units that don't say gauge or absolute
("PSI") are read as gauge on both sides, which is how the dev reports use
them. Among the candidates, pairs are formed greedily, best first: same
temperature, then same page, then the closest value. Each value is used at
most once.

Metrics (overall and per property):
    value_accuracy       matched pairs whose values agree after conversion to
                         field units, within a relative tolerance
    unit_accuracy        matched pairs whose unit_as_printed is the same text
                         up to typography (see unit_text_matches). Units are
                         stored as printed, so this is a transcription score.
    completeness         recall: matched gold values / all gold values
    precision            matched predicted values / predicted values not
                         ignored as duplicates (1 - precision is the share of
                         extra values)
    correct_recall       gold values matched AND with the right value / all
                         gold values: the single "did we get it" number
    provenance_accuracy  matched pairs whose predicted page is the gold page
                         or one of its also_on_pages

A value that can't be converted (an unrecognised unit, for example) is
compared as printed: same number within the tolerance.

Duplicates. Reports often print one value twice, e.g. a saturation pressure
as "237 Barg" and again as "3452 psig", or a gas gravity in the summary and
again on the separator page. The labels hold it once. A predicted value left
unmatched after pairing that could match an already-matched gold value and
has the same value after unit conversion is a restatement, not an extra: it
is ignored (Score.ignored) and left out of the predicted count, so it costs
no precision. A restatement with a different value is still an extra.

Both rules were added on 2026-11-07, before any test-set run, and apply to
every system alike (docs/findings.md, "Scorer fix before the test run").
"""

from __future__ import annotations

import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field

from pvt_agent.label_conventions import SCORER_IGNORES_TEST_TYPE
from pvt_agent.labeling import normalize_unit_text
from pvt_agent.schema import ExtractionRecord, PVTValue, Quantity
from pvt_agent.validation.units import PROPERTY_KINDS, Kind, api_to_density, convert

DEFAULT_REL_TOL = 0.005  # 0.5%: print rounding of 3-4 significant figures
PRESSURE_TOL_PSI = 2.0  # pressures within 2 psi (or 0.1%) are the same step
PRESSURE_TOL_REL = 0.001
TEMP_TOL_F = 1.0


@dataclass(frozen=True)
class Pair:
    """One matched (gold, predicted) pair and how it scored."""

    gold: int  # index in gold.values
    pred: int  # index in pred.values
    value_ok: bool
    unit_ok: bool
    page_ok: bool


@dataclass
class Counts:
    """Counts for one property (or overall); the metrics are ratios of these."""

    gold: int = 0
    pred: int = 0  # predicted values, duplicates (ignored) not included
    matched: int = 0
    ignored: int = 0  # predicted restatements of a matched gold value
    value_ok: int = 0
    unit_ok: int = 0
    page_ok: int = 0

    @staticmethod
    def _ratio(n: int, d: int) -> float | None:
        return n / d if d else None

    @property
    def value_accuracy(self) -> float | None:
        return self._ratio(self.value_ok, self.matched)

    @property
    def unit_accuracy(self) -> float | None:
        return self._ratio(self.unit_ok, self.matched)

    @property
    def completeness(self) -> float | None:
        return self._ratio(self.matched, self.gold)

    @property
    def precision(self) -> float | None:
        return self._ratio(self.matched, self.pred)

    @property
    def correct_recall(self) -> float | None:
        return self._ratio(self.value_ok, self.gold)

    @property
    def provenance_accuracy(self) -> float | None:
        return self._ratio(self.page_ok, self.matched)

    def metrics(self) -> dict[str, float | int | None]:
        return {"gold": self.gold, "pred": self.pred, "matched": self.matched,
                "extra": self.pred - self.matched, "ignored": self.ignored,
                "value_accuracy": self.value_accuracy, "unit_accuracy": self.unit_accuracy,
                "completeness": self.completeness, "precision": self.precision,
                "correct_recall": self.correct_recall,
                "provenance_accuracy": self.provenance_accuracy}


@dataclass
class Score:
    """Result of score(): overall and per-property counts, plus the details
    needed to see what went wrong."""

    report_id: str
    overall: Counts
    by_property: dict[str, Counts]
    pairs: list[Pair]
    missed: list[int] = field(default_factory=list)  # gold indices with no match
    extra: list[int] = field(default_factory=list)  # pred indices with no match
    ignored: list[int] = field(default_factory=list)  # pred indices that restate a match

    def summary(self) -> dict:
        return {"report_id": self.report_id, **self.overall.metrics(),
                "by_property": {k: c.metrics() for k, c in sorted(self.by_property.items())}}

    def table(self) -> str:
        """The per-property breakdown as fixed-width text."""
        def pct(x: float | None) -> str:
            return "   -" if x is None else f"{100 * x:4.0f}"

        head = (f"{'property':<26}{'gold':>5}{'pred':>5}{'match':>6}"
                f"{'value%':>7}{'unit%':>6}{'recall%':>8}{'prec%':>6}{'page%':>6}")
        rows = [head, "-" * len(head)]
        for name, c in sorted(self.by_property.items()) + [("OVERALL", self.overall)]:
            rows.append(f"{name:<26}{c.gold:>5}{c.pred:>5}{c.matched:>6}"
                        f"{pct(c.value_accuracy):>7}{pct(c.unit_accuracy):>6}"
                        f"{pct(c.completeness):>8}{pct(c.precision):>6}"
                        f"{pct(c.provenance_accuracy):>6}")
        return "\n".join(rows)


# --------------------------------------------------------------------------
# Unit text
# --------------------------------------------------------------------------


def score_unit_text(unit: str | None) -> str:
    """Unit text as the scorer compares it: typography removed.

    On top of labeling.normalize_unit_text (case, whitespace and every dot
    ignored, so trailing periods too), Unicode compatibility forms are
    folded: superscript and subscript digits become plain digits ("Sm³" ->
    "sm3"), the superscript minus becomes "-", "℉" becomes "°f". The scans
    print "m3" and "m³" for the same unit, and an extractor that writes
    plain text should not lose unit accuracy for it.

    This lives here, not in labeling.normalize_unit_text, because the frozen
    label conventions use that one; changing it would change how labels are
    settled.
    """
    # NFKC turns the superscript minus into U+2212; the scans type "-".
    text = unicodedata.normalize("NFKC", unit or "").replace("\u2212", "-")
    return normalize_unit_text(text)


def unit_text_matches(a: str | None, b: str | None) -> bool:
    """Same unit_as_printed up to typography (score_unit_text)."""
    return score_unit_text(a) == score_unit_text(b)


# --------------------------------------------------------------------------
# Conversions used for matching
# --------------------------------------------------------------------------


def _pressure_psia(q: Quantity | None) -> float | None:
    if q is None:
        return None
    c = convert(q.value, q.unit, Kind.PRESSURE)
    if not c.ok and c.problem == "ambiguous_gauge":
        c = convert(q.value, q.unit, Kind.PRESSURE, assume_gauge="gauge")
    return c.value if c.ok else None


def _temp_f(q: Quantity | None) -> float | None:
    if q is None:
        return None
    c = convert(q.value, q.unit, Kind.TEMPERATURE)
    return c.value if c.ok else None


def _field_value(v: PVTValue) -> tuple[Kind, float] | None:
    """The value in field units, or None if its unit can't be converted."""
    if v.value is None:
        return None
    c = convert(v.value, v.unit_as_printed, PROPERTY_KINDS[v.property], description=v.basis)
    if not c.ok:
        return None
    if c.kind is Kind.API and Kind.DENSITY in PROPERTY_KINDS[v.property]:
        return Kind.DENSITY, api_to_density(c.value)  # compare gravity and density alike
    return c.kind, c.value


def _close(a: float, b: float, rel_tol: float) -> bool:
    return abs(a - b) <= rel_tol * max(abs(a), abs(b)) + 1e-12


def value_matches(gold: PVTValue, pred: PVTValue, rel_tol: float = DEFAULT_REL_TOL) -> bool:
    """Same value after conversion (or as printed if either can't be converted)."""
    if gold.value is None or pred.value is None:
        return gold.value is None and pred.value is None
    fg, fp = _field_value(gold), _field_value(pred)
    if fg is not None and fp is not None and fg[0] == fp[0]:
        return _close(fg[1], fp[1], rel_tol)
    return _close(gold.value, pred.value, rel_tol)


def _same_pressure(a: PVTValue, b: PVTValue) -> bool:
    if (a.pressure is None) != (b.pressure is None):
        return False
    if a.pressure is None:
        return True
    pa, pb = _pressure_psia(a.pressure), _pressure_psia(b.pressure)
    if pa is None or pb is None:  # unconvertible: same number and unit text
        return (a.pressure.value == b.pressure.value
                and unit_text_matches(a.pressure.unit, b.pressure.unit))
    return abs(pa - pb) <= max(PRESSURE_TOL_PSI, PRESSURE_TOL_REL * max(abs(pa), abs(pb)))


def can_match(gold: PVTValue, pred: PVTValue) -> bool:
    """Same property, test type (unless ignored for it) and pressure."""
    if gold.property != pred.property:
        return False
    if gold.property not in SCORER_IGNORES_TEST_TYPE and gold.test_type != pred.test_type:
        return False
    return _same_pressure(gold, pred)


def _page_ok(gold: PVTValue, pred: PVTValue) -> bool:
    return pred.provenance.page in {gold.provenance.page, *gold.provenance.also_on_pages}


# --------------------------------------------------------------------------
# Scoring
# --------------------------------------------------------------------------


def score(pred: ExtractionRecord, gold: ExtractionRecord, rel_tol: float = DEFAULT_REL_TOL) -> Score:
    """Score predicted values against labels for one report.

    Raises ValueError if the two records are for different reports.
    """
    if pred.report_id != gold.report_id:
        raise ValueError(f"different reports: {pred.report_id} vs {gold.report_id}")

    cands = []
    for gi, g in enumerate(gold.values):
        for pi, p in enumerate(pred.values):
            if not can_match(g, p):
                continue
            tg, tp = _temp_f(g.temperature), _temp_f(p.temperature)
            temp_cost = 0 if (tg is None or tp is None or abs(tg - tp) <= TEMP_TOL_F) else 1
            page_cost = 0 if _page_ok(g, p) else 1
            fg, fp = _field_value(g), _field_value(p)
            if fg is not None and fp is not None and fg[0] == fp[0]:
                gap = abs(fg[1] - fp[1]) / max(abs(fg[1]), abs(fp[1]), 1e-12)
            elif g.value is not None and p.value is not None:
                gap = abs(g.value - p.value) / max(abs(g.value), abs(p.value), 1e-12)
            else:
                gap = 0.0 if g.value is p.value else 1.0
            cands.append((temp_cost, page_cost, gap, gi, pi))
    cands.sort()

    used_g, used_p, pairs = set(), set(), []
    for _, _, _, gi, pi in cands:
        if gi in used_g or pi in used_p:
            continue
        used_g.add(gi)
        used_p.add(pi)
        g, p = gold.values[gi], pred.values[pi]
        pairs.append(Pair(gi, pi, value_matches(g, p, rel_tol),
                          unit_text_matches(g.unit_as_printed, p.unit_as_printed),
                          _page_ok(g, p)))
    pairs.sort(key=lambda x: x.gold)

    # Restatements: an unmatched prediction equal to a matched gold value.
    ignored = sorted({pi for _, _, _, gi, pi in cands
                      if pi not in used_p and gi in used_g
                      and value_matches(gold.values[gi], pred.values[pi], rel_tol)})

    overall = Counts()
    by_prop: dict[str, Counts] = defaultdict(Counts)
    for v in gold.values:
        overall.gold += 1
        by_prop[v.property.value].gold += 1
    for pi, v in enumerate(pred.values):
        key = "ignored" if pi in ignored else "pred"
        for c in (overall, by_prop[v.property.value]):
            setattr(c, key, getattr(c, key) + 1)
    for pr in pairs:
        for c in (overall, by_prop[gold.values[pr.gold].property.value]):
            c.matched += 1
            c.value_ok += pr.value_ok
            c.unit_ok += pr.unit_ok
            c.page_ok += pr.page_ok

    return Score(gold.report_id, overall, dict(by_prop), pairs,
                 missed=[i for i in range(len(gold.values)) if i not in used_g],
                 extra=[i for i in range(len(pred.values))
                        if i not in used_p and i not in ignored],
                 ignored=ignored)
