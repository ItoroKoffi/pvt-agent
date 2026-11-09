"""
Validation rules for one ExtractionRecord.

`run_checks(record)` runs every rule and returns a ValidationReport. Each
finding is a CheckResult whose `suggested_action` is what the agent should
try next (its recovery trigger):

    reread_page_vision    look at the page image again (OCR or reading error)
    search_other_section  the answer is probably stated elsewhere in the report
    convert_units         the number fits if read in another unit
    compare_correlation   check the value against a correlation estimate
    ask_user              a genuine ambiguity only a person can resolve
    none                  informational

Rules:
    R1  units present, recognised, of the right kind; bare psi/bar flagged as
        ambiguous; two bubble-point pressures one atmosphere apart flagged
        as a probable psig/psia mix-up. A unit described only in a footnote
        (kept in the value's basis text) counts as present (info only).
    R2  plausible ranges
    R3  DL trends below Pb: Rs and Bo fall, viscosity and density rise
    R4  CCE relative volume: 1.0 at Pb, < 1 above, > 1 below
    R5  Pb <= reservoir pressure (warn: saturated reservoir / gas cap)
    R6  internal consistency: DL Rs at Pb agrees, DL Bo is largest at Pb,
        separator Bofb < DL Bodb and Rsfb < Rsdb (info only for a
        single-stage flash, which need not follow it)
    R7  decimal shift / OCR digit error: ~10x or 0.1x neighbours or the
        correlation estimate
    R8  correlation plausibility (warn only)
    R9  conflicting duplicates: same property and conditions, different value
        (cells of one separator table are never duplicates of each other)
    R10 Rs/Bo reference basis: residual-oil (DL) vs stock-tank
        (separator/corrected) must match the test type
    R11 OCR cross-check (warn): a value read by vision whose number is not in
        its page's OCR text; needs the OCR text (run_checks(..., ocr=...))
    R12 table consistency (warn): within one table (same page and
        table_label), a value whose unit or Rs/Bo reference basis differs
        from the majority of its property's values, or whose row-pressure
        unit differs from the majority of the table's rows

All values are compared in field units (units.FIELD_UNIT). Values whose
unit can't be converted are reported by R1 and skipped by the numeric
rules, so nothing is compared on a guessed unit.

Thresholds: config.Thresholds (tune on dev reports only).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field, replace
from enum import StrEnum
from functools import cached_property
from itertools import combinations

from pvt_agent.schema import ExtractionRecord, PVTValue
from pvt_agent.schema import PVTProperty as P
from pvt_agent.schema import TestType as TT  # noqa: N814
from pvt_agent.validation import correlations as corr
from pvt_agent.validation.config import DEFAULT_THRESHOLDS, Thresholds
from pvt_agent.validation.ocr_match import appears_in
from pvt_agent.validation.units import (
    ATM_PSI,
    FIELD_UNIT,
    PROPERTY_KINDS,
    Conversion,
    Kind,
    api_to_density,
    convert,
    density_to_api,
    reference_basis,
    units_of_kind,
)

# --------------------------------------------------------------------------
# Result types
# --------------------------------------------------------------------------


class Severity(StrEnum):
    ERROR = "error"
    WARN = "warn"
    INFO = "info"


class Action(StrEnum):
    REREAD_PAGE_VISION = "reread_page_vision"
    SEARCH_OTHER_SECTION = "search_other_section"
    CONVERT_UNITS = "convert_units"
    COMPARE_CORRELATION = "compare_correlation"
    ASK_USER = "ask_user"
    NONE = "none"


@dataclass(frozen=True)
class CheckResult:
    """One finding. `values` are indices into record.values. `target` is set
    when the finding is about one value that a targeted reread can settle:
    {"property": ..., "pressure": <row pressure as printed> | None}."""

    rule_id: str
    severity: Severity
    message: str
    values: tuple[int, ...]
    suggested_action: Action
    target: dict | None = None


@dataclass
class ValidationReport:
    """All findings for one record."""

    report_id: str
    results: list[CheckResult] = field(default_factory=list)

    def of(self, severity: Severity) -> list[CheckResult]:
        return [r for r in self.results if r.severity == severity]

    @property
    def errors(self) -> list[CheckResult]:
        return self.of(Severity.ERROR)

    @property
    def warnings(self) -> list[CheckResult]:
        return self.of(Severity.WARN)

    @property
    def ok(self) -> bool:
        """True if there are no errors (warnings and info allowed)."""
        return not self.errors

    def by_rule(self, rule_id: str) -> list[CheckResult]:
        return [r for r in self.results if r.rule_id == rule_id]

    def fired(self, rule_id: str) -> bool:
        """True if the rule raised an error or a warning (info doesn't count)."""
        return any(r.severity != Severity.INFO for r in self.by_rule(rule_id))

    def summary(self) -> dict:
        by_rule: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for r in self.results:
            by_rule[r.rule_id][r.severity.value] += 1
        actions = sorted({r.suggested_action.value for r in self.results
                          if r.severity != Severity.INFO and r.suggested_action != Action.NONE})
        return {
            "report_id": self.report_id,
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "info": len(self.of(Severity.INFO)),
            "by_rule": {k: dict(v) for k, v in sorted(by_rule.items())},
            "actions": actions,
        }

    def to_dict(self) -> dict:
        return {"summary": self.summary(), "results": [asdict(r) for r in self.results]}


# --------------------------------------------------------------------------
# Context: field-unit views of the record, computed once
# --------------------------------------------------------------------------


def _same_sample(a: str | None, b: str | None) -> bool:
    """Values with no sample id are assumed to belong to any sample."""
    return a is None or b is None or a == b


class _Ctx:
    """The record plus converted values and lookups shared by the rules."""

    def __init__(self, record: ExtractionRecord, cfg: Thresholds,
                 ocr: Callable[[int], str | None] | None = None) -> None:
        self.rec, self.cfg, self.ocr = record, cfg, ocr
        self.v: list[PVTValue] = record.values
        self.conv: list[Conversion] = [
            convert(v.value, v.unit_as_printed, PROPERTY_KINDS[v.property], description=v.basis)
            for v in self.v]
        # Oil density printed as °API (DL residual oil) is compared as g/cm3.
        for i, v in enumerate(self.v):
            c = self.conv[i]
            if v.property == P.OIL_DENSITY and c.ok and c.kind is Kind.API:
                self.conv[i] = replace(c, value=api_to_density(c.value), kind=Kind.DENSITY,
                                       unit=FIELD_UNIT[Kind.DENSITY], flags=c.flags + ("from_api",))
        self.p_conv: list[Conversion | None] = [
            convert(v.pressure.value, v.pressure.unit, Kind.PRESSURE) if v.pressure else None
            for v in self.v]
        self.t_conv: list[Conversion | None] = [
            convert(v.temperature.value, v.temperature.unit, Kind.TEMPERATURE) if v.temperature else None
            for v in self.v]

    # -- field-unit accessors (None if not convertible) --------------------

    def val(self, i: int) -> float | None:
        return self.conv[i].value if self.conv[i].ok else None

    def p(self, i: int) -> float | None:
        c = self.p_conv[i]
        return c.value if c is not None and c.ok else None

    def t(self, i: int) -> float | None:
        c = self.t_conv[i]
        return c.value if c is not None and c.ok else None

    def idx(self, prop: P, *test_types: TT) -> list[int]:
        """Indices of values with this property (and one of these test types)."""
        return [i for i, v in enumerate(self.v)
                if v.property == prop and (not test_types or v.test_type in test_types)]

    def api(self, i: int) -> float | None:
        """Stock-tank gravity in °API, converting a density if needed."""
        x = self.val(i)
        if x is None:
            return None
        return density_to_api(x) if self.conv[i].kind is Kind.DENSITY else x

    # -- report-level quantities -------------------------------------------

    @cached_property
    def reservoir_temp_f(self) -> float | None:
        vals = [self.val(i) for i in self.idx(P.RESERVOIR_TEMPERATURE)]
        vals = [x for x in vals if x is not None]
        if vals:
            return vals[0]
        # Fall back to the temperature the CCE / DL tests were run at.
        temps = [self.t(i) for i, v in enumerate(self.v) if v.test_type in (TT.CCE, TT.DL)]
        temps = [x for x in temps if x is not None]
        return max(temps) if temps else None

    def at_reservoir_temp(self, i: int) -> bool:
        """True if value i was measured at reservoir temperature (or no
        temperature is given). Excludes e.g. ambient bubble-point checks."""
        t, tres = self.t(i), self.reservoir_temp_f
        return t is None or tres is None or abs(t - tres) <= self.cfg.temp_match_f

    def reservoir_pb(self) -> list[int]:
        """Bubble-point values at reservoir conditions (not ambient checks
        or field DST values)."""
        return [i for i in self.idx(P.BUBBLE_POINT_PRESSURE)
                if self.v[i].test_type in (TT.CCE, TT.DL, TT.UNKNOWN)
                and self.at_reservoir_temp(i) and self.val(i) is not None]

    @cached_property
    def samples(self) -> list[str | None]:
        """Distinct sample ids of DL/CCE values (None if none are given)."""
        ids = {v.sample_id for v in self.v if v.test_type in (TT.CCE, TT.DL)}
        named = sorted(s for s in ids if s is not None)
        return named or [None]

    def series(self, prop: P, test_type: TT, sample: str | None) -> list[int]:
        """Indices of one table column, highest pressure first.

        Rows at the same pressure are ordered hottest first, so the DL
        residual-oil row (0 psig at 60 °F) follows the 0 psig reservoir-
        temperature row.
        """
        rows = [i for i in self.idx(prop, test_type)
                if _same_sample(self.v[i].sample_id, sample)
                and self.p(i) is not None and self.val(i) is not None]
        return sorted(rows, key=lambda i: (-self.p(i), -(self.t(i) or 0)))

    def pb_for(self, sample: str | None) -> tuple[float | None, int | None]:
        """Reservoir bubble point (psia) for a sample and the value it came
        from: the CCE Pb if reported, else the top of the DL table."""
        for i in self.reservoir_pb():
            if _same_sample(self.v[i].sample_id, sample) and self.v[i].test_type == TT.CCE:
                return self.val(i), i
        for i in self.reservoir_pb():
            if _same_sample(self.v[i].sample_id, sample):
                return self.val(i), i
        dl = [i for prop in (P.SOLUTION_GOR, P.OIL_FVF) for i in self.series(prop, TT.DL, sample)]
        if dl:
            top = max(dl, key=lambda i: self.p(i))
            return self.p(top), top
        return None, None

    def at_pb(self, idxs: Iterable[int], pb: float) -> list[int]:
        return [i for i in idxs if self.p(i) is not None and self.cfg.pressures_match(self.p(i), pb)]

    # -- correlation inputs ----------------------------------------------------

    @cached_property
    def corr_inputs(self) -> dict:
        """Inputs for Standing / Vasquez-Beggs, or the names of what's missing.

        Rs and Bo must be on a stock-tank basis, so they come from the
        separator / flash test (Rsfb, Bofb), never from DL. Choices:
          API      first stock-tank gravity/density
          gas_sg   flash gas gravity, else mean separator gas gravity
          rs_stb   flash GOR, else the largest separator GOR (the total)
          temp     reservoir temperature
        """
        api = next((self.api(i) for i in self.idx(P.STOCK_TANK_API_OR_DENSITY)
                    if self.api(i) is not None), None)
        gas = [i for i in self.idx(P.GAS_GRAVITY, TT.FLASH) if self.val(i) is not None] or \
              [i for i in self.idx(P.GAS_GRAVITY, TT.SEPARATOR) if self.val(i) is not None]
        gas_sg = sum(self.val(i) for i in gas) / len(gas) if gas else None
        rs_idx = [i for i in self.idx(P.SOLUTION_GOR, TT.FLASH) if self.val(i) is not None] or \
                 [i for i in self.idx(P.SOLUTION_GOR, TT.SEPARATOR) if self.val(i) is not None]
        rs_i = max(rs_idx, key=self.val) if rs_idx else None
        sep_i = gas[0] if gas else rs_i  # separator conditions for the VB correction
        out = {"api": api, "gas_sg": gas_sg, "temp_f": self.reservoir_temp_f,
               "rs_stb": self.val(rs_i) if rs_i is not None else None, "rs_index": rs_i,
               "sep_p": self.p(sep_i) if sep_i is not None else None,
               "sep_t": self.t(sep_i) if sep_i is not None else None}
        out["missing"] = [k for k in ("api", "gas_sg", "temp_f", "rs_stb") if out[k] is None]
        return out

    def vb_gas_sg(self) -> float:
        ci = self.corr_inputs
        if ci["sep_p"] and ci["sep_t"] is not None:
            return corr.vb_gas_sg_100psig(ci["gas_sg"], ci["api"], ci["sep_t"], ci["sep_p"]).value
        return ci["gas_sg"]


Rule = Callable[[_Ctx], list[CheckResult]]


def _r(rule: str, sev: Severity, msg: str, idx: Iterable[int], act: Action) -> CheckResult:
    return CheckResult(rule, sev, msg, tuple(idx), act)


def _desc(ctx: _Ctx, i: int) -> str:
    """Short description of value i for messages."""
    v = ctx.v[i]
    at = f" at {v.pressure.value:g} {v.pressure.unit}" if v.pressure else ""
    unit = f" {v.unit_as_printed}" if v.unit_as_printed else ""
    return f"{v.property.value} {v.value:g}{unit} ({v.test_type.value}{at}, p.{v.provenance.page})"


# --------------------------------------------------------------------------
# R1 units
# --------------------------------------------------------------------------


def r1_units(ctx: _Ctx) -> list[CheckResult]:
    out = []

    def report(i: int, c: Conversion, what: str, raw: str | None, needs: str) -> None:
        """One finding for a failed conversion; `needs` names the expected kind."""
        if c.ok:
            return
        where = f"({_desc(ctx, i)})"
        if c.problem == "ambiguous_gauge":
            out.append(_r("R1", Severity.WARN, f"{what}: '{raw}' does not say gauge or absolute; "
                          f"look for the report's convention {where}", [i],
                          Action.SEARCH_OTHER_SECTION))
        elif c.problem == "missing":
            out.append(_r("R1", Severity.WARN, f"{what}: no unit printed, expected {needs} {where}",
                          [i], Action.REREAD_PAGE_VISION))
        elif c.problem == "wrong_kind":
            out.append(_r("R1", Severity.ERROR, f"{what}: '{raw}' is a {c.parsed.kind.value} unit, "
                          f"expected {needs} {where}", [i], Action.REREAD_PAGE_VISION))
        else:
            out.append(_r("R1", Severity.ERROR, f"{what}: unit '{raw}' not recognised, expected "
                          f"{needs} {where}", [i], Action.REREAD_PAGE_VISION))

    for i, v in enumerate(ctx.v):
        kinds = "/".join(k.value for k in PROPERTY_KINDS[v.property])
        report(i, ctx.conv[i], "value", v.unit_as_printed, f"a {kinds} unit")
        if "unit_from_description" in ctx.conv[i].flags:
            # The table prints the unit only in a footnote (dev tuning, see config.py).
            out.append(_r("R1", Severity.INFO, f"value: no unit printed; read "
                          f"{ctx.conv[i].parsed.canonical} from the footnote/basis text "
                          f"({_desc(ctx, i)})", [i], Action.NONE))
        if ctx.p_conv[i] is not None:
            report(i, ctx.p_conv[i], "pressure condition", v.pressure.unit, "a pressure unit")
        if ctx.t_conv[i] is not None:
            report(i, ctx.t_conv[i], "temperature condition", v.temperature.unit, "a temperature unit")

    out += _gauge_mixups(ctx)
    return out


def _gauge_mixups(ctx: _Ctx) -> list[CheckResult]:
    """Bubble-point pressures from different places that differ by one atmosphere.

    The CCE bubble point, the top of the DL table and the CCE row where the
    relative volume is 1.0 should all be the same pressure. If two of them
    are exactly 14.7 psi apart, one was almost certainly read as psig and
    the other as psia (or the label is wrong).
    """
    out, cfg = [], ctx.cfg
    for sample in ctx.samples:
        anchors: list[tuple[float, int, str]] = []
        for i in ctx.reservoir_pb():
            if _same_sample(ctx.v[i].sample_id, sample):
                anchors.append((ctx.val(i), i, "reported bubble point"))
        dl = [i for prop in (P.SOLUTION_GOR, P.OIL_FVF) for i in ctx.series(prop, TT.DL, sample)]
        if dl:
            top = max(dl, key=ctx.p)
            anchors.append((ctx.p(top), top, "top of the DL table"))
        for i in ctx.series(P.RELATIVE_VOLUME, TT.CCE, sample):
            if abs(ctx.val(i) - 1.0) <= cfg.cce_print_tol:
                anchors.append((ctx.p(i), i, "CCE row with relative volume 1.0"))
        for (pa, ia, la), (pb, ib, lb) in combinations(anchors, 2):
            if la != lb and abs(abs(pa - pb) - ATM_PSI) <= cfg.gauge_offset_tol_psi:
                out.append(_r("R1", Severity.ERROR,
                              f"{la} ({pa:.1f} psia) and {lb} ({pb:.1f} psia) differ by one "
                              f"atmosphere: probable psig/psia mix-up", [ia, ib],
                              Action.SEARCH_OTHER_SECTION))
    return out


# --------------------------------------------------------------------------
# R2 ranges
# --------------------------------------------------------------------------


def r2_ranges(ctx: _Ctx) -> list[CheckResult]:
    out = []
    for i, v in enumerate(ctx.v):
        rng = ctx.cfg.range_for(v.property, v.test_type)
        x = ctx.api(i) if v.property == P.STOCK_TANK_API_OR_DENSITY else ctx.val(i)
        if rng is None or x is None:
            continue
        lo, hi = rng
        if lo <= x <= hi:
            continue
        alt = _alternative_units(ctx, i, lo, hi)
        if alt:
            out.append(_r("R2", Severity.ERROR,
                          f"{_desc(ctx, i)} = {x:g} {ctx.conv[i].unit} is outside {lo:g}-{hi:g}; "
                          f"it would fit if the unit were {', '.join(alt)}", [i], Action.CONVERT_UNITS))
        else:
            out.append(_r("R2", Severity.ERROR,
                          f"{_desc(ctx, i)} = {x:g} {ctx.conv[i].unit} is outside the plausible "
                          f"range {lo:g}-{hi:g}", [i], Action.REREAD_PAGE_VISION))
    return out


def _alternative_units(ctx: _Ctx, i: int, lo: float, hi: float) -> list[str]:
    """Other units of the same kind under which the printed number is plausible."""
    c = ctx.conv[i]
    if c.parsed is None:
        return []
    alts = []
    for u in units_of_kind(c.kind):
        if u.canonical == c.parsed.canonical:
            continue
        x = ctx.v[i].value * u.scale + u.add
        if c.kind is Kind.DENSITY and ctx.v[i].property == P.STOCK_TANK_API_OR_DENSITY:
            x = density_to_api(x)
        if lo <= x <= hi:
            alts.append(u.canonical)
    return alts


# --------------------------------------------------------------------------
# R3 DL trends
# --------------------------------------------------------------------------

# +1: value rises as pressure falls below Pb; -1: value falls.
DL_TRENDS = {P.SOLUTION_GOR: -1, P.OIL_FVF: -1, P.OIL_VISCOSITY: +1, P.OIL_DENSITY: +1}


def r3_dl_trends(ctx: _Ctx) -> list[CheckResult]:
    out, tol = [], ctx.cfg.trend_rel_tol
    for sample in ctx.samples:
        pb, _ = ctx.pb_for(sample)
        for prop, direction in DL_TRENDS.items():
            rows = ctx.series(prop, TT.DL, sample)
            if pb is not None:
                rows = [i for i in rows if ctx.p(i) <= pb or ctx.cfg.pressures_match(ctx.p(i), pb)]
            for a, b in zip(rows, rows[1:]):  # a at higher pressure than b
                va, vb = ctx.val(a), ctx.val(b)
                wrong = vb > va * (1 + tol) if direction < 0 else vb < va * (1 - tol)
                if wrong:
                    trend = "fall" if direction < 0 else "rise"
                    out.append(_r("R3", Severity.ERROR,
                                  f"DL {prop.value} should {trend} as pressure drops below Pb, but "
                                  f"goes {va:g} -> {vb:g} ({_desc(ctx, a)} -> {_desc(ctx, b)})",
                                  [a, b], Action.REREAD_PAGE_VISION))
    return out


# --------------------------------------------------------------------------
# R4 CCE relative volume
# --------------------------------------------------------------------------


def r4_cce(ctx: _Ctx) -> list[CheckResult]:
    out, cfg = [], ctx.cfg
    for sample in ctx.samples:
        rows = ctx.series(P.RELATIVE_VOLUME, TT.CCE, sample)
        if not rows:
            continue
        pbs = [i for i in ctx.reservoir_pb()
               if ctx.v[i].test_type == TT.CCE and _same_sample(ctx.v[i].sample_id, sample)]
        if not pbs:
            out.append(_r("R4", Severity.INFO, "CCE relative volumes found but no CCE bubble "
                          "point, so they can't be checked", rows, Action.SEARCH_OTHER_SECTION))
            continue
        pb_i = pbs[0]
        pb = ctx.val(pb_i)
        for i in rows:
            p, rv = ctx.p(i), ctx.val(i)
            if cfg.pressures_match(p, pb):
                if abs(rv - 1.0) > cfg.cce_rv_at_pb_tol:
                    out.append(_r("R4", Severity.ERROR, f"relative volume at Pb should be 1.0, "
                                  f"is {rv:g} ({_desc(ctx, i)})", [i, pb_i], Action.REREAD_PAGE_VISION))
            elif p > pb and rv > 1.0 + cfg.cce_print_tol:
                out.append(_r("R4", Severity.ERROR, f"above Pb the relative volume should be < 1, "
                              f"is {rv:g} ({_desc(ctx, i)})", [i, pb_i], Action.REREAD_PAGE_VISION))
            elif p < pb and rv < 1.0 - cfg.cce_print_tol:
                out.append(_r("R4", Severity.ERROR, f"below Pb the relative volume should be > 1, "
                              f"is {rv:g} ({_desc(ctx, i)})", [i, pb_i], Action.REREAD_PAGE_VISION))
    return out


# --------------------------------------------------------------------------
# R5 Pb vs reservoir pressure
# --------------------------------------------------------------------------


def r5_pb_vs_reservoir(ctx: _Ctx) -> list[CheckResult]:
    out = []
    pres = [i for i in ctx.idx(P.RESERVOIR_PRESSURE) if ctx.val(i) is not None]
    for r in pres:
        for b in ctx.reservoir_pb():
            if ctx.val(b) > ctx.val(r) and not ctx.cfg.pressures_match(ctx.val(b), ctx.val(r)):
                out.append(_r("R5", Severity.WARN,
                              f"bubble point {ctx.val(b):.0f} psia is above reservoir pressure "
                              f"{ctx.val(r):.0f} psia: a saturated reservoir with a possible gas "
                              f"cap, or one of the values is wrong", [b, r], Action.COMPARE_CORRELATION))
    return out


# --------------------------------------------------------------------------
# R6 internal consistency
# --------------------------------------------------------------------------


def r6_consistency(ctx: _Ctx) -> list[CheckResult]:
    out, cfg = [], ctx.cfg
    for sample in ctx.samples:
        pb, _ = ctx.pb_for(sample)
        if pb is None:
            continue
        rs_dl = ctx.series(P.SOLUTION_GOR, TT.DL, sample)
        bo_dl = ctx.series(P.OIL_FVF, TT.DL, sample)

        # (a) every DL Rs reported at Pb (table row, summary) must agree.
        rs_at_pb = ctx.at_pb(rs_dl, pb)
        for a, b in combinations(rs_at_pb, 2):
            if _rel_diff(ctx.val(a), ctx.val(b)) > cfg.consistency_rel_tol:
                out.append(_r("R6", Severity.ERROR, f"DL Rs at Pb reported as both {ctx.val(a):g} "
                              f"and {ctx.val(b):g}", [a, b], Action.REREAD_PAGE_VISION))

        # (b) DL Bo is largest at Pb (oil swells with gas until Pb).
        if bo_dl:
            top = max(bo_dl, key=ctx.val)
            if not cfg.pressures_match(ctx.p(top), pb):
                out.append(_r("R6", Severity.ERROR, f"largest DL Bo ({ctx.val(top):g}) is at "
                              f"{ctx.p(top):.0f} psia, not at Pb ({pb:.0f} psia)", [top],
                              Action.REREAD_PAGE_VISION))

        # (c) separator values per STB are smaller than DL values per residual bbl.
        # That holds for a multi-stage separator test. A single-stage flash
        # to stock-tank conditions liberates more gas and shrinks the oil
        # more, so its Bofb and Rsfb can exceed the DL values: info only
        # (dev tuning, see config.py).
        bodb = [ctx.val(i) for i in ctx.at_pb(bo_dl, pb)]
        rsdb = [ctx.val(i) for i in rs_at_pb]
        for prop, dl_vals, label in ((P.OIL_FVF, bodb, "Bodb"), (P.SOLUTION_GOR, rsdb, "Rsdb")):
            if not dl_vals:
                continue
            for i in ctx.idx(prop, TT.SEPARATOR, TT.FLASH):
                if ctx.val(i) is not None and _same_sample(ctx.v[i].sample_id, sample) \
                        and ctx.val(i) >= dl_vals[0]:
                    flash = ctx.v[i].test_type == TT.FLASH
                    test = "single-stage flash" if flash else "separator"
                    out.append(_r("R6", Severity.INFO if flash else Severity.WARN,
                                  f"{test} {prop.value} {ctx.val(i):g} is not below DL "
                                  f"{label} {dl_vals[0]:g} ({_desc(ctx, i)})", [i],
                                  Action.NONE if flash else Action.SEARCH_OTHER_SECTION))

        # The DL table should start at the bubble point found by CCE.
        dl_top = [i for i in rs_dl + bo_dl]
        if dl_top:
            top_p = max(ctx.p(i) for i in dl_top)
            if not cfg.pressures_match(top_p, pb):
                top_i = max(dl_top, key=ctx.p)
                out.append(_r("R6", Severity.WARN, f"DL table starts at {top_p:.0f} psia but the "
                              f"bubble point is {pb:.0f} psia", [top_i], Action.SEARCH_OTHER_SECTION))
    return out


def _rel_diff(a: float, b: float) -> float:
    return abs(a - b) / max(abs(a), abs(b), 1e-12)


# --------------------------------------------------------------------------
# R7 decimal shift / digit error
# --------------------------------------------------------------------------

# Columns checked against their neighbours: (property, test type, check the
# low-pressure end). Gas FVF is left out: it changes roughly as 1/p, so
# legitimate neighbours can differ several-fold. Rs skips its low-pressure
# end: it falls towards 0 at atmospheric pressure (corrected Rs can be a
# few scf/bbl), so a small last value there is normal.
SHIFT_SERIES = [
    (P.SOLUTION_GOR, TT.DL, False), (P.OIL_FVF, TT.DL, True), (P.OIL_DENSITY, TT.DL, True),
    (P.OIL_VISCOSITY, TT.DL, True), (P.GAS_Z_FACTOR, TT.DL, True),
    (P.SOLUTION_GOR, TT.CORRECTED_TO_SEPARATOR, False),
    (P.OIL_FVF, TT.CORRECTED_TO_SEPARATOR, True),
    (P.RELATIVE_VOLUME, TT.CCE, True),
]


def r7_decimal_shift(ctx: _Ctx) -> list[CheckResult]:
    out = []
    for sample in ctx.samples:
        for prop, tt, low_end in SHIFT_SERIES:
            out += _shift_in_series(ctx, ctx.series(prop, tt, sample), low_end)
    out += _shift_vs_correlation(ctx)
    return out


def _shift_in_series(ctx: _Ctx, rows: list[int], check_low_end: bool = True) -> list[CheckResult]:
    """Flag a point that is ~10x (or 0.1x) BOTH its neighbours.

    Comparing with both neighbours (not an interpolation) means a single
    bad point does not make the points next to it look bad too. At the end
    of a series there is one neighbour, so the neighbour and the next point
    must be ordinary relative to each other. `rows` run from high to low
    pressure; check_low_end=False skips the last (lowest-pressure) point.
    """
    cfg, out = ctx.cfg, []
    vals = [ctx.val(i) for i in rows]

    def far(a: float, b: float) -> bool:  # a vs b beyond the shift ratio
        if a <= 0 or b <= 0:
            return False
        r = a / b
        return r >= cfg.shift_ratio or r <= 1 / cfg.shift_ratio

    def ordinary(a: float, b: float) -> bool:
        return a > 0 and b > 0 and 1 / cfg.neighbour_ordinary_ratio <= a / b <= cfg.neighbour_ordinary_ratio

    n = len(rows)
    for k in range(n):
        x = vals[k]
        if 0 < k < n - 1:
            bad = far(x, vals[k - 1]) and far(x, vals[k + 1]) and \
                (x > vals[k - 1]) == (x > vals[k + 1])
        elif n >= 3 and k == 0:
            bad = far(x, vals[1]) and ordinary(vals[1], vals[2])
        elif n >= 3 and k == n - 1 and check_low_end:
            bad = far(x, vals[-2]) and ordinary(vals[-2], vals[-3])
        else:
            bad = False
        if bad:
            out.append(_r("R7", Severity.ERROR, f"{_desc(ctx, rows[k])} is about "
                          f"{_ratio_text(x, vals[k - 1] if k else vals[1])} its neighbours: possible "
                          f"decimal shift or misread digit", [rows[k]], Action.REREAD_PAGE_VISION))
    return out


def _ratio_text(x: float, ref: float) -> str:
    r = x / ref
    # r == 0 (a value read as 0) has no "1/n of" form; it crashed here before
    # (crash fix after the freeze, docs/findings.md).
    return f"{r:.1f}x" if r >= 1 or r == 0 else f"1/{1 / r:.1f} of"


def _real_estimates(*makers: Callable[[], corr.Estimate]) -> list[corr.Estimate]:
    """The estimates that could be computed and are real numbers.

    A negative input (a misread or corrupted GOR, Pb or gas gravity) makes
    a correlation raise a domain error (math.sqrt), an absurd one an
    overflow (10**x), or, through a negative
    base to a fractional power, return a complex number, which crashed the
    `e.value > 0` comparison of R7 and R8. Such an estimate says nothing
    about the value, so it is left out, as a non-positive one already was.
    Inputs that never crashed give the same estimates as before. Crash fix
    after the freeze (docs/findings.md, "Bug fixes after the freeze").
    """
    out = []
    for make in makers:
        try:
            e = make()
        except (ValueError, ZeroDivisionError, OverflowError, TypeError):
            continue  # TypeError: a complex input compared with a data range
        if isinstance(e.value, (int, float)):
            out.append(e)
    return out


def _correlation_estimates(ctx: _Ctx) -> dict[int, list[corr.Estimate]]:
    """Correlation estimates for the reservoir Pb, separator Bo and Rsfb."""
    ci = ctx.corr_inputs
    if ci["missing"]:
        return {}
    api, gas, temp, rs = ci["api"], ci["gas_sg"], ci["temp_f"], ci["rs_stb"]
    try:
        gas_vb = ctx.vb_gas_sg()
    except (ValueError, ZeroDivisionError, OverflowError, TypeError):
        gas_vb = None  # its VB estimates are left out below (crash fix, _real_estimates)
    est: dict[int, list[corr.Estimate]] = {}
    for i in ctx.reservoir_pb():
        est[i] = _real_estimates(lambda: corr.standing_pb(rs, gas, api, temp),
                                 lambda: corr.vb_pb(rs, gas_vb, api, temp))
    for i in ctx.idx(P.OIL_FVF, TT.SEPARATOR, TT.FLASH):
        if ctx.val(i) is not None:
            est[i] = _real_estimates(lambda: corr.standing_bo(rs, gas, api, temp),
                                     lambda: corr.vb_bo_saturated(rs, gas_vb, api, temp))
    pbs = ctx.reservoir_pb()
    if pbs and ci["rs_index"] is not None:
        pb = ctx.val(pbs[0])
        est[ci["rs_index"]] = _real_estimates(lambda: corr.standing_rs(pb, gas, api, temp),
                                              lambda: corr.vb_rs(pb, gas_vb, api, temp))
    return est


def _shift_vs_correlation(ctx: _Ctx) -> list[CheckResult]:
    out, cfg = [], ctx.cfg
    for i, ests in _correlation_estimates(ctx).items():
        x = ctx.val(i)
        ratios = [x / e.value for e in ests if e.value > 0]
        if ratios and all(r >= cfg.shift_ratio or r <= 1 / cfg.shift_ratio for r in ratios):
            out.append(_r("R7", Severity.ERROR, f"{_desc(ctx, i)} is about "
                          f"{_ratio_text(x, ests[0].value)} the correlation estimate "
                          f"({ests[0].value:.3g}): possible decimal shift or misread digit",
                          [i], Action.REREAD_PAGE_VISION))
    return out


# --------------------------------------------------------------------------
# R8 correlation plausibility
# --------------------------------------------------------------------------


def r8_correlations(ctx: _Ctx) -> list[CheckResult]:
    ci, cfg = ctx.corr_inputs, ctx.cfg
    if ci["missing"]:
        return [_r("R8", Severity.INFO, f"correlation check skipped: no {', '.join(ci['missing'])}",
                   [], Action.NONE)]
    out = []
    for i, ests in _correlation_estimates(ctx).items():
        x = ctx.val(i)
        ratios = [x / e.value for e in ests if e.value > 0]
        if not ratios or all(r >= cfg.shift_ratio or r <= 1 / cfg.shift_ratio for r in ratios):
            continue  # R7 territory
        devs = [abs(r - 1) for r in ratios]
        if min(devs) > cfg.correlation_warn_rel:
            detail = "; ".join(f"{e.method} {e.value:.3g}" + (f" [{', '.join(e.out_of_range)}]"
                               if e.out_of_range else "") for e in ests)
            out.append(_r("R8", Severity.WARN, f"{_desc(ctx, i)} differs from every correlation "
                          f"by more than {cfg.correlation_warn_rel:.0%} ({detail})", [i], Action.NONE))
    return out


# --------------------------------------------------------------------------
# R9 conflicting duplicates
# --------------------------------------------------------------------------


def r9_duplicates(ctx: _Ctx) -> list[CheckResult]:
    out, cfg = [], ctx.cfg
    for a, b in combinations(range(len(ctx.v)), 2):
        va, vb = ctx.v[a], ctx.v[b]
        if va.property != vb.property or not _same_sample(va.sample_id, vb.sample_id):
            continue
        xa, xb = ctx.val(a), ctx.val(b)
        if xa is None or xb is None or not _same_conditions(ctx, a, b):
            continue
        if _same_separator_table(va, vb):
            continue
        if _rel_diff(xa, xb) <= cfg.duplicate_rel_tol:
            continue
        ba = reference_basis(va.property, va.test_type, va.unit_as_printed, va.basis)
        bb = reference_basis(vb.property, vb.test_type, vb.unit_as_printed, vb.basis)
        if va.test_type != vb.test_type or (ba.stated or ba.expected) != (bb.stated or bb.expected):
            out.append(_r("R9", Severity.INFO, f"{va.property.value} {xa:g} vs {xb:g} at the same "
                          f"conditions, explained by test type/basis ({va.test_type.value} vs "
                          f"{vb.test_type.value})", [a, b], Action.NONE))
        else:
            out.append(_r("R9", Severity.WARN, f"conflicting values for the same quantity: "
                          f"{_desc(ctx, a)} vs {_desc(ctx, b)}; nothing in test type or basis "
                          f"explains the difference", [a, b], Action.ASK_USER))
    return out


def _same_separator_table(a: PVTValue, b: PVTValue) -> bool:
    """Both values are cells of one separator/flash table.

    A separator table prints several values of one property at the same
    stage conditions: GOR per barrel of stage oil and per stock-tank
    barrel, separator gas and stock-tank gas, and a 0-psig stock-tank
    stage in every test. Those cells are different quantities, so R9 does
    not compare them (dev tuning, see config.py); it still compares a
    separator value with the same value printed elsewhere.
    """
    sep = (TT.SEPARATOR, TT.FLASH)
    return (a.test_type in sep and b.test_type in sep
            and a.provenance.page == b.provenance.page
            and a.provenance.table_label == b.provenance.table_label)


def _same_conditions(ctx: _Ctx, a: int, b: int) -> bool:
    """Same pressure and temperature (both absent, or both present and matching)."""
    pa, pb = ctx.p(a), ctx.p(b)
    if (ctx.v[a].pressure is None) != (ctx.v[b].pressure is None):
        return False
    if pa is not None and pb is not None and not ctx.cfg.pressures_match(pa, pb):
        return False
    if ctx.v[a].pressure is not None and (pa is None or pb is None):
        return False  # unconvertible pressure: can't tell
    ta, tb = ctx.t(a), ctx.t(b)
    if (ctx.v[a].temperature is None) != (ctx.v[b].temperature is None):
        return False
    if ta is not None and tb is not None and abs(ta - tb) > ctx.cfg.temp_match_f:
        return False
    return True


# --------------------------------------------------------------------------
# R10 reference basis
# --------------------------------------------------------------------------


def r10_basis(ctx: _Ctx) -> list[CheckResult]:
    out = []
    for i, v in enumerate(ctx.v):
        b = reference_basis(v.property, v.test_type, v.unit_as_printed, v.basis)
        if b.conflict:
            stated = b.stated.value if b.stated else "both residual oil and stock tank"
            out.append(_r("R10", Severity.ERROR,
                          f"{_desc(ctx, i)}: a {v.test_type.value} value should be per "
                          f"{b.expected.value.replace('_', ' ')} barrel, but its unit/basis says "
                          f"{stated.replace('_', ' ')}; DL and separator-corrected values must not "
                          f"be mixed", [i], Action.SEARCH_OTHER_SECTION))
    return out


# --------------------------------------------------------------------------
# R11 OCR cross-check
# --------------------------------------------------------------------------


def r11_ocr_cross_check(ctx: _Ctx) -> list[CheckResult]:
    """Warn about a vision reading whose number is not in the page's OCR text.

    The OCR text is a second, independent reading of the same print, so a
    number missing from it may be a vision misread (or an OCR misread: hence
    a warning, and a targeted reread rather than a correction). Pages where
    most values are missing from the OCR are skipped with one info note:
    there the OCR layer is what failed (cfg.r11_min_page_coverage).
    Matching: validation.ocr_match.
    """
    if ctx.ocr is None:
        return []
    texts: dict[int, str] = {}

    def text(page: int) -> str:
        if page not in texts:
            try:
                texts[page] = ctx.ocr(page) or ""
            except (IndexError, KeyError, FileNotFoundError):
                texts[page] = ""
        return texts[page]

    by_page: dict[int, list[int]] = defaultdict(list)
    for i, v in enumerate(ctx.v):
        # A value without a page (baseline output only, schema.Provenance)
        # has no OCR text to compare with: skipped, as R11 can't say anything.
        if v.provenance.page is not None and v.provenance.extraction_method.value in ctx.cfg.r11_methods:
            by_page[v.provenance.page].append(i)
    out = []
    for page, idxs in sorted(by_page.items()):
        missing = [i for i in idxs if not any(
            appears_in(ctx.v[i].value, text(pg))
            for pg in [page, *ctx.v[i].provenance.also_on_pages])]
        if not missing:
            continue
        share = 1 - len(missing) / len(idxs)
        if len(idxs) >= ctx.cfg.r11_min_page_values and share < ctx.cfg.r11_min_page_coverage:
            out.append(_r("R11", Severity.INFO,
                          f"p.{page}: only {share:.0%} of its {len(idxs)} values appear in the OCR "
                          f"text, so the OCR layer can't confirm them; R11 skipped this page",
                          idxs, Action.NONE))
            continue
        for i in missing:
            v = ctx.v[i]
            out.append(CheckResult(
                "R11", Severity.WARN,
                f"{_desc(ctx, i)}: the number {v.value:g} is not in the OCR text of p.{page}; "
                f"reread that value (the vision reading or the OCR may be wrong)",
                (i,), Action.REREAD_PAGE_VISION,
                target={"property": v.property.value,
                        "pressure": v.pressure.value if v.pressure else None}))
    return out


# --------------------------------------------------------------------------
# R12 table consistency
# --------------------------------------------------------------------------


def _unit_key(unit: str | None) -> str:
    """Unit text compared within a table: case, spaces and dots ignored
    (the same normalisation as labeling.normalize_unit_text)."""
    return "".join(ch for ch in (unit or "").lower() if not ch.isspace() and ch != ".")


def _table_key(v: PVTValue) -> tuple[int, str] | None:
    label = " ".join((v.provenance.table_label or "").lower().split())
    return (v.provenance.page, label) if label and v.provenance.page is not None else None


def _minority(ctx: _Ctx, idxs: list[int], key: Callable[[int], str | None]) -> list[int]:
    """Values of `idxs` whose key differs from a strict majority's (keys of
    None are left out: nothing stated, nothing to compare)."""
    keyed = [(i, k) for i in idxs if (k := key(i)) is not None]
    if len(keyed) < ctx.cfg.r12_min_values:
        return []
    counts: dict[str, int] = defaultdict(int)
    for _, k in keyed:
        counts[k] += 1
    top, n = max(counts.items(), key=lambda kv: kv[1])
    if n * 2 <= len(keyed):  # no strict majority: e.g. two GOR bases per separator row
        return []
    return [i for i, k in keyed if k != top]


def r12_table_consistency(ctx: _Ctx) -> list[CheckResult]:
    """Warn about a value that disagrees with the rest of its table.

    A table is the values sharing a page and a table_label. One column of
    a printed table has one unit and one basis, and the table has one
    pressure column, so a value that differs from the majority was likely
    read from the wrong header or the wrong table: a unit from the next
    column, residual-oil vs stock-tank basis, psig read as psia on one row.
    "Basis" is the Rs/Bo reference basis that R10 reads from the unit or
    basis text (units.reference_basis), not the free basis text, which
    rightly differs row by row (separator stage conditions, compressibility
    intervals). A warning, with a targeted reread of that value.
    """
    tables: dict[tuple[int, str], list[int]] = defaultdict(list)
    for i, v in enumerate(ctx.v):
        if (key := _table_key(v)) is not None:
            tables[key].append(i)
    out = []
    for (page, label), idxs in sorted(tables.items()):
        by_prop: dict[P, list[int]] = defaultdict(list)
        for i in idxs:
            by_prop[ctx.v[i].property].append(i)
        odd: dict[int, list[str]] = defaultdict(list)
        for prop, group in by_prop.items():
            for i in _minority(ctx, group, lambda i: _unit_key(ctx.v[i].unit_as_printed)):
                odd[i].append(f"unit {ctx.v[i].unit_as_printed!r}")
            for i in _minority(ctx, group, lambda i: (b.stated.value if (b := reference_basis(
                    ctx.v[i].property, ctx.v[i].test_type, ctx.v[i].unit_as_printed,
                    ctx.v[i].basis)).stated else None)):
                odd[i].append("reference basis")
        for i in _minority(ctx, idxs, lambda i: _unit_key(ctx.v[i].pressure.unit)
                           if ctx.v[i].pressure else None):
            odd[i].append(f"row pressure unit {ctx.v[i].pressure.unit!r}")
        for i, what in sorted(odd.items()):
            v = ctx.v[i]
            out.append(CheckResult(
                "R12", Severity.WARN,
                f"{_desc(ctx, i)}: {' and '.join(what)} differs from the rest of its table "
                f"({v.provenance.table_label!r}, p.{page}); reread that value",
                (i,), Action.REREAD_PAGE_VISION,
                target={"property": v.property.value,
                        "pressure": v.pressure.value if v.pressure else None}))
    return out


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------

ALL_RULES: list[Rule] = [
    r1_units, r2_ranges, r3_dl_trends, r4_cce, r5_pb_vs_reservoir,
    r6_consistency, r7_decimal_shift, r8_correlations, r9_duplicates, r10_basis,
    r11_ocr_cross_check, r12_table_consistency,
]


def run_checks(
    record: ExtractionRecord, cfg: Thresholds = DEFAULT_THRESHOLDS, rules: list[Rule] | None = None,
    ocr: Callable[[int], str | None] | None = None,
) -> ValidationReport:
    """Run the validation rules on one record.

    Values with value=None (illegible) are left out of every check; result
    indices still refer to record.values.

    ocr: page (1-based) -> that page's OCR text, for R11. Without it R11 is
    skipped, so the rules still run on a record alone.
    """
    present = [i for i, v in enumerate(record.values) if v.value is not None]
    checked = record if len(present) == len(record.values) else record.model_copy(
        update={"values": [record.values[i] for i in present]})
    ctx = _Ctx(checked, cfg, ocr)
    report = ValidationReport(record.report_id)
    for rule in rules or ALL_RULES:
        report.results += rule(ctx)
    if checked is not record:
        report.results = [replace(r, values=tuple(present[i] for i in r.values))
                          for r in report.results]
    return report
