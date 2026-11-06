"""
All validation thresholds in one place.

TUNE ON DEV REPORTS ONLY (data/splits.json). Never adjust a threshold
because of what a test report or its labels show; see CLAUDE.md.

Starting values: the plausible ranges come from the project spec; the
tolerances are engineering judgment (print precision of 1970s-80s lab
tables, typical correlation error). None has been tuned on report data yet.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pvt_agent.schema import PVTProperty as P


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

    def pressures_match(self, a_psia: float, b_psia: float) -> bool:
        tol = max(self.pressure_match_psi, self.pressure_match_rel * max(abs(a_psia), abs(b_psia)))
        return abs(a_psia - b_psia) <= tol


DEFAULT_THRESHOLDS = Thresholds()
