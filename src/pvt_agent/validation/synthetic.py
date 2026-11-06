"""
A synthetic, physically consistent black-oil record for tests and for the
perturbation-based evaluation. The numbers are made up, not from any report.

The fluid: 35 °API oil, separator gas gravity 0.80, reservoir 4000 psig and
200 °F, bubble point 2500 psig. It was built so that every rule passes:
  - DL (per residual bbl): Rs 650 -> 0, Bo 1.400 -> 1.080 falling,
    density and viscosity rising as pressure drops;
  - CCE relative volume 1.0000 at Pb, < 1 above, > 1 below;
  - separator test (100 psig, 75 °F): Bofb 1.320 < Bodb 1.400 and
    Rsfb 620 < Rsdb 650;
  - corrected-to-separator rows from correlations.correct_dl_to_separator;
  - Standing gives Pb 2502 psia (measured 2515 psia) and Bo 1.370
    (measured 1.320), so correlation checks pass too.
"""

from __future__ import annotations

from pvt_agent.schema import ExtractionRecord, PVTValue, Quantity
from pvt_agent.schema import PVTProperty as P
from pvt_agent.schema import TestType as TT  # noqa: N814
from pvt_agent.validation.correlations import DLRow, correct_dl_to_separator

SAMPLE = "S1"
RES_T = Quantity(value=200, unit="°F")
DL_BASIS = "per barrel of residual oil at 60°F"
STB_BASIS = "per stock-tank barrel at 60°F"

# DL table at 200 °F: pressure psig -> (Rs scf/bbl, Bo bbl/bbl, density g/cm3, viscosity cP)
DL_TABLE = {
    2500: (650, 1.400, 0.700, 0.45),
    2000: (540, 1.350, 0.710, 0.50),
    1500: (435, 1.300, 0.722, 0.57),
    1000: (330, 1.250, 0.735, 0.66),
    500: (215, 1.190, 0.750, 0.80),
    0: (0, 1.080, 0.790, 1.40),
}
# CCE at 200 °F: pressure psig -> relative volume V/Vsat
CCE_TABLE = {4000: 0.9850, 3500: 0.9890, 3000: 0.9940, 2500: 1.0000,
             2000: 1.0800, 1500: 1.2200, 1000: 1.5200}
BOFB, RSFB = 1.320, 620.0


def clean_black_oil_record(report_id: str = "synthetic_black_oil") -> ExtractionRecord:
    """A record that passes every validation rule with no errors or warnings."""
    values: list[PVTValue] = []

    def add(prop: P, value: float, unit: str | None, test: TT, page: int, table: str,
            pressure: float | None = None, temp: Quantity | None = RES_T,
            basis: str | None = None) -> None:
        values.append(PVTValue(
            property=prop, value=value, unit_as_printed=unit, test_type=test,
            pressure=Quantity(value=pressure, unit="psig") if pressure is not None else None,
            temperature=temp, basis=basis, sample_id=SAMPLE,
            provenance={"file": f"{report_id}.pdf", "page": page, "table_label": table,
                        "raw_snippet": f"{pressure if pressure is not None else ''} {value}".strip(),
                        "extraction_method": "manual"},
        ))

    # Summary (page 1)
    add(P.RESERVOIR_TEMPERATURE, 200, "°F", TT.UNKNOWN, 1, "Summary", temp=None)
    add(P.RESERVOIR_PRESSURE, 4000, "psig", TT.UNKNOWN, 1, "Summary", temp=None)
    add(P.BUBBLE_POINT_PRESSURE, 2500, "psig", TT.CCE, 1, "Summary")

    # CCE (page 2)
    for p, rv in CCE_TABLE.items():
        add(P.RELATIVE_VOLUME, rv, None, TT.CCE, 2, "Pressure-Volume Relations", p,
            basis="V/Vsat")

    # DL (page 3)
    t = "Differential Vaporization"
    for p, (rs, bo, rho, mu) in DL_TABLE.items():
        add(P.SOLUTION_GOR, rs, "scf/bbl", TT.DL, 3, t, p, basis=DL_BASIS)
        add(P.OIL_FVF, bo, "bbl/bbl", TT.DL, 3, t, p, basis=DL_BASIS)
        add(P.OIL_DENSITY, rho, "g/cm3", TT.DL, 3, t, p)
        add(P.OIL_VISCOSITY, mu, "cp", TT.DL, 3, t, p)

    # Separator test, 100 psig and 75 °F to stock tank (page 4)
    sep_t = Quantity(value=75, unit="°F")
    t = "Separator Tests"
    add(P.OIL_FVF, BOFB, "rb/STB", TT.SEPARATOR, 4, t, 100, sep_t, STB_BASIS)
    add(P.SOLUTION_GOR, RSFB, "scf/STB", TT.SEPARATOR, 4, t, 100, sep_t, STB_BASIS)
    add(P.GAS_GRAVITY, 0.80, None, TT.SEPARATOR, 4, t, 100, sep_t)
    add(P.STOCK_TANK_API_OR_DENSITY, 35.0, "°API", TT.SEPARATOR, 4, t, temp=None)

    # DL corrected to separator conditions (page 5)
    rows = [DLRow(p, rs, bo) for p, (rs, bo, _, _) in DL_TABLE.items()]
    t = "Differential Vaporization Adjusted to Separator Conditions"
    for r in correct_dl_to_separator(rows, BOFB, RSFB):
        add(P.SOLUTION_GOR, round(r.rs, 1), "scf/STB", TT.CORRECTED_TO_SEPARATOR, 5, t,
            r.pressure, basis=STB_BASIS)
        add(P.OIL_FVF, round(r.bo, 4), "rb/STB", TT.CORRECTED_TO_SEPARATOR, 5, t,
            r.pressure, basis=STB_BASIS)

    return ExtractionRecord(report_id=report_id, wellbore="synthetic", created_by="synthetic",
                            fluid_type="oil", values=values,
                            notes="Synthetic black oil; not from any report.")
