"""pvt_agent.validation.correlations.

Sources:
- AHMED_OILS: the six-oil example data set used throughout Ahmed,
  "Reservoir Engineering Handbook" (chapter on PVT correlations), to compare
  Standing, Vasquez-Beggs and others with measured values.
  VERIFY: these numbers were recalled, not copied from the book. Check the
  six rows (T, Pb, Rs, Bo, API, gas gravity) against your copy.
- Hand calculations: worked by hand from the formulas in the
  correlations.py docstrings (shown in the comments), independently of the
  code, to catch transcription errors in exponents and coefficients.

The tolerances against measured data are loose on purpose. Correlations
are only good to about 10-20%; these tests catch formula mistakes (a wrong
exponent or coefficient gives errors of 50% or more), not correlation
accuracy.
"""

from __future__ import annotations

import pytest

from pvt_agent.validation.correlations import (
    DLRow,
    br_dead_oil_viscosity,
    br_live_oil_viscosity,
    correct_dl_to_separator,
    standing_bo,
    standing_pb,
    standing_rs,
    vb_bo_saturated,
    vb_bo_undersaturated,
    vb_gas_sg_100psig,
    vb_pb,
    vb_rs,
)

# (T °F, Pb psia, Rsb scf/STB, Bob bbl/STB, API, gas SG)
# VERIFY: against Ahmed's six-oil table.
AHMED_OILS = [
    (250, 2377, 751, 1.528, 47.1, 0.851),
    (220, 2620, 768, 1.474, 40.7, 0.855),
    (260, 2051, 693, 1.529, 48.6, 0.911),
    (237, 2884, 968, 1.619, 40.5, 0.898),
    (218, 3045, 943, 1.570, 44.2, 0.781),
    (180, 4239, 807, 1.385, 27.3, 0.848),
]


# -- hand calculations -------------------------------------------------------


def test_standing_pb_hand_calculation() -> None:
    # Oil 1: a = 0.00091*250 - 0.0125*47.1 = -0.36125; 10^a = 0.43511
    # (751/0.851)^0.83 = 882.49^0.83 = 278.6
    # Pb = 18.2 * (278.6*0.43511 - 1.4) = 18.2 * 119.82 = 2181 psia
    # VERIFY: hand arithmetic (rounded to 4 significant figures).
    assert standing_pb(751, 0.851, 47.1, 250).value == pytest.approx(2181, rel=1e-3)


def test_standing_bo_hand_calculation() -> None:
    # Oil 1: γo = 141.5/178.6 = 0.79227; sqrt(0.851/0.79227) = 1.03641
    # 751*1.03641 + 1.25*250 = 778.34 + 312.5 = 1090.84; ^1.2 = 4418
    # Bo = 0.9759 + 0.00012*4418 = 1.506 bbl/STB
    # VERIFY: hand arithmetic.
    assert standing_bo(751, 0.851, 47.1, 250).value == pytest.approx(1.506, abs=1e-3)


def test_vb_hand_calculations() -> None:
    # Synthetic clean oil used in the rule tests: Rs 620, γgs 0.80, API 35, T 200.
    # Pb = [620/(0.0178*0.8) * exp(-23.931*35/660)]^(1/1.187)
    #    = [43539 * 0.28107]^0.84246 = 12238^0.84246 = 2779 psia
    # Bo = 1 + 4.670e-4*620 + 140*(35/0.8)*(1.100e-5 + 1.337e-9*620) = 1.362
    # VERIFY: hand arithmetic.
    assert vb_pb(620, 0.8, 35, 200).value == pytest.approx(2779, rel=1e-3)
    assert vb_bo_saturated(620, 0.8, 35, 200).value == pytest.approx(1.362, abs=1e-3)


def test_beggs_robinson_hand_calculation() -> None:
    # API 35, T 200: z = 3.0324 - 0.02023*35 = 2.32435; y = 10^z = 211.0
    # x = 211.0 * 200^-1.163 = 211.0 * 0.0021097 = 0.4452; μod = 10^x - 1 = 1.787
    # Rs 620: A = 10.715*720^-0.515 = 0.3618; B = 5.44*770^-0.338 = 0.5754
    # μo = 0.3618 * 1.787^0.5754 = 0.505 cP
    # VERIFY: hand arithmetic (code gives 1.785 / 0.505; the 0.002 gap is rounding).
    dead = br_dead_oil_viscosity(35, 200).value
    assert dead == pytest.approx(1.787, abs=0.005)
    assert br_live_oil_viscosity(dead, 620).value == pytest.approx(0.505, abs=0.002)


# -- published data ----------------------------------------------------------


@pytest.mark.parametrize("temp, pb, rs, bo, api, sg", AHMED_OILS)
def test_correlations_near_measured_values(temp, pb, rs, bo, api, sg) -> None:
    # gas SG is used as γgs (no separator correction) for VB here.
    assert standing_pb(rs, sg, api, temp).value == pytest.approx(pb, rel=0.20)
    assert vb_pb(rs, sg, api, temp).value == pytest.approx(pb, rel=0.20)
    assert standing_bo(rs, sg, api, temp).value == pytest.approx(bo, rel=0.06)
    assert vb_bo_saturated(rs, sg, api, temp).value == pytest.approx(bo, rel=0.06)


# -- algebraic properties ----------------------------------------------------


@pytest.mark.parametrize("rs", [100, 500, 1200])
def test_rs_and_pb_are_inverses(rs: float) -> None:
    for api in (25, 40):  # both VB coefficient sets
        pb = standing_pb(rs, 0.8, api, 200).value
        # Not exact: Standing's published Rs exponent 1.2048 is 1/0.83 rounded.
        assert standing_rs(pb, 0.8, api, 200).value == pytest.approx(rs, rel=1e-3)
        pb = vb_pb(rs, 0.8, api, 200).value
        assert vb_rs(pb, 0.8, api, 200).value == pytest.approx(rs, rel=1e-9)


def test_vb_gas_gravity_correction() -> None:
    # At 114.7 psia the correction is zero; above it gravity increases.
    assert vb_gas_sg_100psig(0.8, 35, 75, 114.7).value == pytest.approx(0.8)
    assert vb_gas_sg_100psig(0.8, 35, 75, 300).value > 0.8
    assert vb_gas_sg_100psig(0.8, 35, 75, 50).value < 0.8


def test_vb_undersaturated_bo() -> None:
    bob = vb_bo_saturated(620, 0.8, 35, 200).value
    at_pb = vb_bo_undersaturated(2779, 2779, bob, 620, 0.8, 35, 200)
    above = vb_bo_undersaturated(4000, 2779, bob, 620, 0.8, 35, 200)
    assert at_pb.value == pytest.approx(bob)
    assert above.value < bob  # oil compresses above Pb
    below = vb_bo_undersaturated(2000, 2779, bob, 620, 0.8, 35, 200)
    assert any("p<pb" in f for f in below.out_of_range)


def test_viscosity_trends() -> None:
    assert br_dead_oil_viscosity(35, 250).value < br_dead_oil_viscosity(35, 150).value
    assert br_dead_oil_viscosity(45, 200).value < br_dead_oil_viscosity(25, 200).value
    dead = br_dead_oil_viscosity(35, 200).value
    assert br_live_oil_viscosity(dead, 800).value < dead


def test_out_of_range_inputs_flagged() -> None:
    assert standing_pb(620, 0.8, 35, 200).in_range
    est = standing_pb(620, 0.8, 35, 300)  # Standing's data stop at 258 °F
    assert not est.in_range and est.out_of_range == ("temp_f=300 outside 100-258",)
    assert est.value > 0  # still returned


# -- DL to separator correction ------------------------------------------------


def test_correct_dl_to_separator_hand_example() -> None:
    # Bofb/Bodb = 1.32/1.40 = 0.942857
    # 1500 psig: Bo = 1.300*0.942857 = 1.22571; Rs = 620 - (650-435)*0.942857 = 417.29
    #    0 psig: Bo = 1.080*0.942857 = 1.01829; Rs = 620 - 650*0.942857 = 7.14
    rows = [DLRow(2500, 650, 1.400), DLRow(1500, 435, 1.300), DLRow(0, 0, 1.080)]
    out = correct_dl_to_separator(rows, bofb=1.32, rsfb=620)
    assert [r.pressure for r in out] == [2500, 1500, 0]
    assert (out[0].bo, out[0].rs) == (pytest.approx(1.32), pytest.approx(620))  # equals Bofb, Rsfb at Pb
    assert (out[1].bo, out[1].rs) == (pytest.approx(1.22571, abs=1e-5), pytest.approx(417.29, abs=0.01))
    assert (out[2].bo, out[2].rs) == (pytest.approx(1.01829, abs=1e-5), pytest.approx(7.14, abs=0.01))


def test_correction_flags_negative_rs_and_handles_rows_above_pb() -> None:
    rows = [DLRow(3000, 650, 1.390), DLRow(2500, 650, 1.400), DLRow(0, 0, 1.080)]
    out = correct_dl_to_separator(rows, bofb=1.32, rsfb=580, pb=2500)
    assert out[0].rs == 580  # no liberation above Pb
    assert out[2].rs < 0 and out[2].flags == ("negative_rs",)
