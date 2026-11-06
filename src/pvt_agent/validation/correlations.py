"""
Black-oil PVT correlations used as plausibility checks, in field units.

Inputs: pressure psia, temperature °F, Rs scf/STB, oil gravity °API, gas
specific gravity (air = 1). Outputs: Pb psia, Rs scf/STB, Bo bbl/STB,
viscosity cP.

Correlations are fitted to limited data sets and are typically within
10-20% of lab values, so they are used for warnings (rule R8) and for
order-of-magnitude checks (rule R7), never to overrule a lab value.

Every function returns an `Estimate`: the value, plus `out_of_range`
naming each input outside the correlation's published data range. An
estimate made outside the range is still returned; the caller decides how
much to trust it.

Data ranges below are as tabulated in common textbooks (e.g. Ahmed,
Reservoir Engineering Handbook; McCain, The Properties of Petroleum
Fluids). VERIFY: check each range against your textbook; they were
written from memory and are documented here, not derived.

Basis matters: these correlations were fitted to SEPARATOR / stock-tank
data (Rs per STB, Bo per STB). DL values (per barrel of residual oil)
must be corrected to separator conditions before comparison (see
correct_dl_to_separator).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

# --------------------------------------------------------------------------
# Result type and range checking
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Estimate:
    """A correlation estimate and any inputs outside the data range."""

    value: float
    unit: str
    method: str
    out_of_range: tuple[str, ...] = ()

    @property
    def in_range(self) -> bool:
        return not self.out_of_range


def _range_flags(ranges: dict[str, tuple[float, float]], **inputs: float) -> tuple[str, ...]:
    """'name=value outside lo-hi' for each input outside its range."""
    flags = []
    for name, value in inputs.items():
        lo, hi = ranges[name]
        if not lo <= value <= hi:
            flags.append(f"{name}={value:g} outside {lo:g}-{hi:g}")
    return tuple(flags)


# --------------------------------------------------------------------------
# Standing (1947)
# --------------------------------------------------------------------------

# Standing's California crude data (105 points, 22 crudes).
STANDING_RANGES: dict[str, tuple[float, float]] = {
    "pb": (130, 7000),  # psia
    "temp_f": (100, 258),
    "rs": (20, 1425),  # scf/STB
    "api": (16.5, 63.8),
    "gas_sg": (0.59, 0.95),
    "bo": (1.024, 2.15),  # bbl/STB
}


def standing_pb(rs: float, gas_sg: float, api: float, temp_f: float) -> Estimate:
    """Bubble point pressure (psia), Standing (1947).

        Pb = 18.2 [ (Rs/γg)^0.83 · 10^a − 1.4 ],  a = 0.00091 T − 0.0125 API

    Data range: Pb 130-7000 psia, T 100-258 °F, Rs 20-1425 scf/STB,
    API 16.5-63.8, γg 0.59-0.95.
    """
    a = 0.00091 * temp_f - 0.0125 * api
    pb = 18.2 * ((rs / gas_sg) ** 0.83 * 10**a - 1.4)
    flags = _range_flags(STANDING_RANGES, rs=rs, gas_sg=gas_sg, api=api, temp_f=temp_f)
    return Estimate(pb, "psia", "Standing (1947) Pb", flags)


def standing_rs(p: float, gas_sg: float, api: float, temp_f: float) -> Estimate:
    """Solution GOR (scf/STB) at p <= Pb, Standing (1947); the inverse of standing_pb.

        Rs = γg [ (p/18.2 + 1.4) · 10^x ]^1.2048,  x = 0.0125 API − 0.00091 T

    Data range: as standing_pb (p in place of Pb).
    """
    x = 0.0125 * api - 0.00091 * temp_f
    rs = gas_sg * ((p / 18.2 + 1.4) * 10**x) ** 1.2048
    flags = _range_flags(STANDING_RANGES, pb=p, gas_sg=gas_sg, api=api, temp_f=temp_f)
    return Estimate(rs, "scf/STB", "Standing (1947) Rs", flags)


def standing_bo(rs: float, gas_sg: float, api: float, temp_f: float) -> Estimate:
    """Saturated oil FVF (bbl/STB) at p <= Pb, Standing (1947).

        Bo = 0.9759 + 0.000120 [ Rs (γg/γo)^0.5 + 1.25 T ]^1.2,
        γo = 141.5 / (API + 131.5)

    Data range: Bo 1.024-2.15 bbl/STB; inputs as standing_pb.
    """
    gamma_o = 141.5 / (api + 131.5)
    bo = 0.9759 + 0.000120 * (rs * math.sqrt(gas_sg / gamma_o) + 1.25 * temp_f) ** 1.2
    flags = _range_flags(STANDING_RANGES, rs=rs, gas_sg=gas_sg, api=api, temp_f=temp_f)
    return Estimate(bo, "bbl/STB", "Standing (1947) Bo", flags)


# --------------------------------------------------------------------------
# Vasquez and Beggs (1980)
# --------------------------------------------------------------------------

# About 600 crudes, 6000 data points.
VB_RANGES: dict[str, tuple[float, float]] = {
    "pb": (50, 5250),  # psia
    "p": (141, 9515),  # psia, undersaturated Bo
    "temp_f": (70, 295),
    "rs": (20, 2070),
    "api": (16, 58),
    "gas_sg": (0.56, 1.18),
    "bo": (1.028, 2.226),
    "sep_p": (60, 565),  # psia
    "sep_t": (76, 150),  # °F
}

# Coefficients for API <= 30 and API > 30.
_VB_RS = {True: (0.0362, 1.0937, 25.7240), False: (0.0178, 1.1870, 23.931)}
_VB_BO = {True: (4.677e-4, 1.751e-5, -1.811e-8), False: (4.670e-4, 1.100e-5, 1.337e-9)}


def vb_gas_sg_100psig(gas_sg: float, api: float, sep_temp_f: float, sep_p_psia: float) -> Estimate:
    """Gas gravity corrected to a 100 psig (114.7 psia) separator, Vasquez-Beggs.

        γgs = γg [ 1 + 5.912e-5 · API · Tsep · log10(psep / 114.7) ]

    The VB correlations use γgs, not the gravity at the actual separator
    pressure. Data range: psep 60-565 psia, Tsep 76-150 °F.
    """
    gs = gas_sg * (1 + 5.912e-5 * api * sep_temp_f * math.log10(sep_p_psia / 114.7))
    flags = _range_flags(VB_RANGES, sep_p=sep_p_psia, sep_t=sep_temp_f)
    return Estimate(gs, "", "Vasquez-Beggs (1980) gas gravity at 100 psig", flags)


def vb_rs(p: float, gas_sg_100: float, api: float, temp_f: float) -> Estimate:
    """Solution GOR (scf/STB) at p <= Pb, Vasquez-Beggs (1980).

        Rs = C1 γgs p^C2 exp[ C3 API / (T + 460) ]
        API <= 30: C1 0.0362, C2 1.0937, C3 25.7240
        API  > 30: C1 0.0178, C2 1.1870, C3 23.931

    gas_sg_100 is γgs (see vb_gas_sg_100psig). Data range: Pb 50-5250 psia,
    T 70-295 °F, Rs 20-2070 scf/STB, API 16-58, γg 0.56-1.18.
    """
    c1, c2, c3 = _VB_RS[api <= 30]
    rs = c1 * gas_sg_100 * p**c2 * math.exp(c3 * api / (temp_f + 460))
    flags = _range_flags(VB_RANGES, pb=p, gas_sg=gas_sg_100, api=api, temp_f=temp_f)
    return Estimate(rs, "scf/STB", "Vasquez-Beggs (1980) Rs", flags)


def vb_pb(rs: float, gas_sg_100: float, api: float, temp_f: float) -> Estimate:
    """Bubble point (psia) by inverting vb_rs at Rs = Rsb.

        Pb = [ Rs / (C1 γgs exp(C3 API / (T + 460))) ]^(1/C2)

    Data range: as vb_rs.
    """
    c1, c2, c3 = _VB_RS[api <= 30]
    pb = (rs / (c1 * gas_sg_100 * math.exp(c3 * api / (temp_f + 460)))) ** (1 / c2)
    flags = _range_flags(VB_RANGES, rs=rs, gas_sg=gas_sg_100, api=api, temp_f=temp_f)
    return Estimate(pb, "psia", "Vasquez-Beggs (1980) Pb", flags)


def vb_bo_saturated(rs: float, gas_sg_100: float, api: float, temp_f: float) -> Estimate:
    """Oil FVF (bbl/STB) at p <= Pb, Vasquez-Beggs (1980).

        Bo = 1 + C1 Rs + (T − 60)(API / γgs)(C2 + C3 Rs)
        API <= 30: C1 4.677e-4, C2 1.751e-5, C3 −1.811e-8
        API  > 30: C1 4.670e-4, C2 1.100e-5, C3 1.337e-9

    Data range: Bo 1.028-2.226 bbl/STB; inputs as vb_rs.
    """
    c1, c2, c3 = _VB_BO[api <= 30]
    bo = 1 + c1 * rs + (temp_f - 60) * (api / gas_sg_100) * (c2 + c3 * rs)
    flags = _range_flags(VB_RANGES, rs=rs, gas_sg=gas_sg_100, api=api, temp_f=temp_f)
    return Estimate(bo, "bbl/STB", "Vasquez-Beggs (1980) Bo saturated", flags)


def vb_bo_undersaturated(
    p: float, pb: float, bob: float, rsb: float, gas_sg_100: float, api: float, temp_f: float
) -> Estimate:
    """Oil FVF (bbl/STB) at p >= Pb, from Bob and the VB compressibility.

        co = A / p,  A = 1e-5 (−1433 + 5 Rsb + 17.2 T − 1180 γgs + 12.61 API)
        Bo = Bob · exp[ A · ln(pb / p) ]      (co integrated from pb to p)

    Data range: p 141-9515 psia, plus the vb_rs ranges. If p < pb the
    formula does not apply and "p<pb" is added to out_of_range.
    """
    a = 1e-5 * (-1433 + 5 * rsb + 17.2 * temp_f - 1180 * gas_sg_100 + 12.61 * api)
    bo = bob * math.exp(a * math.log(pb / p))
    flags = _range_flags(VB_RANGES, p=p, rs=rsb, gas_sg=gas_sg_100, api=api, temp_f=temp_f)
    if p < pb:
        flags += ("p<pb: undersaturated formula used below the bubble point",)
    return Estimate(bo, "bbl/STB", "Vasquez-Beggs (1980) Bo undersaturated", flags)


# --------------------------------------------------------------------------
# Beggs and Robinson (1975) viscosity
# --------------------------------------------------------------------------

BR_RANGES: dict[str, tuple[float, float]] = {
    "temp_f": (70, 295),
    "api": (16, 58),
    "rs": (20, 2070),
}


def br_dead_oil_viscosity(api: float, temp_f: float) -> Estimate:
    """Dead (gas-free) oil viscosity (cP), Beggs-Robinson (1975).

        μod = 10^x − 1,  x = y T^−1.163,  y = 10^z,  z = 3.0324 − 0.02023 API

    Data range: T 70-295 °F, API 16-58.
    """
    z = 3.0324 - 0.02023 * api
    x = 10**z * temp_f**-1.163
    flags = _range_flags(BR_RANGES, api=api, temp_f=temp_f)
    return Estimate(10**x - 1, "cP", "Beggs-Robinson (1975) dead oil", flags)


def br_live_oil_viscosity(mu_od: float, rs: float) -> Estimate:
    """Saturated (live) oil viscosity (cP) at p <= Pb, Beggs-Robinson (1975).

        μo = A μod^B,  A = 10.715 (Rs + 100)^−0.515,  B = 5.44 (Rs + 150)^−0.338

    Data range: Rs 20-2070 scf/STB (plus the dead-oil ranges).
    """
    a = 10.715 * (rs + 100) ** -0.515
    b = 5.44 * (rs + 150) ** -0.338
    flags = _range_flags(BR_RANGES, rs=rs)
    return Estimate(a * mu_od**b, "cP", "Beggs-Robinson (1975) live oil", flags)


# --------------------------------------------------------------------------
# DL -> separator correction
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class DLRow:
    """One differential liberation row: Rs and Bo per barrel of residual oil."""

    pressure: float
    rs: float
    bo: float


@dataclass(frozen=True)
class CorrectedRow:
    """A DL row adjusted to separator (stock-tank) basis."""

    pressure: float
    rs: float
    bo: float
    flags: tuple[str, ...] = ()


def correct_dl_to_separator(
    dl_rows: Sequence[DLRow], bofb: float, rsfb: float, pb: float | None = None
) -> list[CorrectedRow]:
    """Adjust DL Rs and Bo to separator conditions (the standard method).

        Bo = Bod · (Bofb / Bodb)
        Rs = Rsfb − (Rsdb − Rsd) · (Bofb / Bodb)

    Bodb and Rsdb are the DL values at the bubble point; Bofb and Rsfb come
    from the chosen separator test. Above Pb no gas is liberated, so Rs is
    Rsfb there and only Bo is scaled.

    Args:
        dl_rows: DL rows, any order, pressures in one consistent unit.
        bofb, rsfb: separator-test Bo and Rs at the bubble point (per STB).
        pb: bubble point in the same pressure unit; defaults to the highest
            DL pressure (DL tables start at Pb).

    Returns:
        Corrected rows in input order. A row whose corrected Rs comes out
        negative (a known artefact of the method near atmospheric pressure)
        is kept and flagged "negative_rs".
    """
    if not dl_rows:
        return []
    if pb is None:
        pb_row = max(dl_rows, key=lambda r: r.pressure)
    else:
        pb_row = min(dl_rows, key=lambda r: abs(r.pressure - pb))
    pb = pb_row.pressure
    factor = bofb / pb_row.bo

    out = []
    for r in dl_rows:
        bo = r.bo * factor
        rs = rsfb if r.pressure > pb else rsfb - (pb_row.rs - r.rs) * factor
        flags = ("negative_rs",) if rs < 0 else ()
        out.append(CorrectedRow(r.pressure, rs, bo, flags))
    return out
