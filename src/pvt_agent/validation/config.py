"""
All validation thresholds in one place.

TUNE ON DEV REPORTS ONLY (data/splits.json). Never adjust a threshold
because of what a test report or its labels show; see CLAUDE.md.

Starting values: the plausible ranges come from the project spec; the
tolerances are engineering judgment (print precision of 1970s-80s lab
tables, typical correlation error).

Dev tuning log (changes made after running the rules on the double-read
labels of the two dev oil reports, 34/10-7 and 6407/9-1):

2026-11-06
  1. R1 footnote units. Both reports print the Rs and Bg units only in
     footnotes; the labels keep unit_as_printed empty and the footnote in
     basis. units.unit_from_description() now reads "<volume> per
     <volume>" from that text, so these values are converted and checked
     (R1 info instead of a "no unit" warning). [units.py, rules.py]
  2. R1 printed qualifiers. "°API @ 60°F.", "SCF per Tank Barrel At 60°F",
     "m3/Sm3 Resid oil" and "Sm3/Sm3 STO" were "not recognised".
     units.split_unit_qualifiers() strips a reference condition or basis
     word, and the basis word sets the unit's basis. [units.py]
  3. R10 metric basis. "Sm3" was read as "stock tank", which made every DL
     value printed per "Sm3 residual oil" an R10 error. Sm3 is a
     standard-condition m3 for both bases; only STO / Resid oil / Stm3
     state one. [units.py]
  4. R9 separator tables. Separator-stage vs stock-tank GOR at one stage,
     and the 0-psig stage gas gravity of each separator test, were
     reported as conflicting duplicates. Cells of one separator/flash
     table are no longer compared with each other. [rules.py]
  5. R6 flash vs DL. "Bofb < Bodb, Rsfb < Rsdb" holds for multi-stage
     separators, not for a single-stage flash (34/10-7: flash Bo 1.498 vs
     DL 1.452). It was already a warning; for FLASH it is now info only
     (not sent to review). Separator tests stay a warning. [rules.py]
  6. R2 DL gas gravity: dl_gas_gravity_range below. The last DL steps
     liberate heavy gas (6407/9-1 prints 2.13 at 0 psig).

2026-11-06, agent tuning round 1
  7. New rule R11, OCR cross-check (rules.r11_ocr_cross_check,
     validation/ocr_match.py). The matching repairs and
     r11_min_page_coverage below were set on the dev labels; see the
     comment there for the numbers.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pvt_agent.schema import PVTProperty as P
from pvt_agent.schema import TestType as TT  # noqa: N814


def _default_ranges() -> dict[P, tuple[float, float]]:
    # R2 plausible ranges, in field units (see units.FIELD_UNIT).
    return {
        P.OIL_FVF: (1.0, 3.0),  # bbl/bbl (rb/STB or per residual bbl)
        P.SOLUTION_GOR: (0.0, 3000.0),  # scf/bbl
        P.BUBBLE_POINT_PRESSURE: (50.0, 8000.0),  # psia
        P.RESERVOIR_TEMPERATURE: (60.0, 350.0),  # °F
        P.STOCK_TANK_API_OR_DENSITY: (10.0, 60.0),  # °API (densities converted)
        P.GAS_GRAVITY: (0.55, 1.8),  # air = 1
        P.OIL_VISCOSITY: (0.1, 100.0),  # cP, live oil
        P.OIL_DENSITY: (0.5, 1.0),  # g/cm3
    }


@dataclass(frozen=True)
class Thresholds:
    """Validation thresholds. Pass a modified copy to run_checks() to experiment."""

    # R2: plausible ranges by property.
    ranges: dict[P, tuple[float, float]] = field(default_factory=_default_ranges)
    # R2: incremental DL gas gravity. The last DL steps liberate mostly
    # C3-C6 (propane 1.52, butane 2.01, pentane 2.49, hexane 2.97), so the
    # ceiling is about hexane rather than the 1.8 used for separator gas.
    # Dev tuning 2026-11-06: 6407/9-1 prints 2.13 at 0 psig.
    dl_gas_gravity_range: tuple[float, float] = (0.55, 3.0)

    # Two pressures "match" (same step, same bubble point) if they differ by
    # less than max(pressure_match_psi, pressure_match_rel * p).
    pressure_match_psi: float = 2.0
    pressure_match_rel: float = 0.001
    # Two temperatures match within this many °F.
    temp_match_f: float = 5.0

    # R1: two bubble-point pressures that differ by one atmosphere
    # (14.696 psi) give or take this much suggest a psig/psia mix-up.
    gauge_offset_tol_psi: float = 1.0

    # R3: a step in the wrong direction smaller than this (relative) is
    # treated as print rounding, not a trend violation.
    trend_rel_tol: float = 0.002

    # R4: relative volume at Pb must be within this of 1.0 (spec: ±0.5%) ...
    cce_rv_at_pb_tol: float = 0.005
    # ... and on either side of Pb may touch 1.0 within print precision.
    cce_print_tol: float = 0.0005

    # R6: values that must be equal (e.g. two DL Rs at Pb) may differ by this.
    consistency_rel_tol: float = 0.01

    # R7: a value this many times (or 1/this) its neighbours or a
    # correlation estimate is a suspected decimal shift / digit error.
    shift_ratio: float = 5.0
    # R7 at a series end: the neighbour pair used as reference must itself
    # be ordinary (ratio within this), so one bad point doesn't implicate
    # the point next to it.
    neighbour_ordinary_ratio: float = 2.0

    # R8: warn if the measured value differs from EVERY correlation
    # estimate by more than this (correlations are good to ~10-20%).
    correlation_warn_rel: float = 0.25

    # R9: same property, same conditions, values differing by more than this.
    duplicate_rel_tol: float = 0.005

    # R11: which values are cross-checked against the page's OCR text. Only
    # vision readings: a value read from the OCR text can't be checked
    # against itself, and hand labels are the reference.
    r11_methods: tuple[str, ...] = ("vision",)
    # R11: skip a page when fewer than this share of its values appear in
    # its OCR text. Then the OCR layer, not the reading, is what's missing.
    # Dev labels (all correct values), share found per page:
    # 6407/9-1 every page 1.0; 34/10-7 p.4 0.0 (no numbers OCR'd),
    # p.20 0.64, p.12 0.71, p.10 0.79, p.8 0.80, p.22 0.93. A single-digit
    # vision misread barely moves the share, so 0.8 keeps R11 on clean pages
    # and silences it where the OCR misreads every fifth number.
    r11_min_page_coverage: float = 0.8
    # R11: pages with fewer values than this are always checked (a share
    # of 1 or 2 values says nothing about the OCR layer).
    r11_min_page_values: int = 4

    # R12: a table column (or the table's pressure column) needs this many
    # values with a stated unit/basis before its majority means anything.
    r12_min_values: int = 3

    def range_for(self, prop: P, test_type: TT) -> tuple[float, float] | None:
        """R2 plausible range for a property measured in a given test."""
        if prop == P.GAS_GRAVITY and test_type == TT.DL:
            return self.dl_gas_gravity_range
        return self.ranges.get(prop)

    def pressures_match(self, a_psia: float, b_psia: float) -> bool:
        tol = max(self.pressure_match_psi, self.pressure_match_rel * max(abs(a_psia), abs(b_psia)))
        return abs(a_psia - b_psia) <= tol


DEFAULT_THRESHOLDS = Thresholds()
