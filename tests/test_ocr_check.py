"""Rule R11 (OCR cross-check) and its number matching, on made-up OCR text.

No report data: the OCR quirks below are typed in, modelled on what the dev
pages show (see validation/ocr_match.py).
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from pvt_agent.schema import ExtractionMethod
from pvt_agent.validation.config import DEFAULT_THRESHOLDS
from pvt_agent.validation.ocr_match import appears_in, repair, value_signature
from pvt_agent.validation.rules import Action, Severity, r11_ocr_cross_check, run_checks
from pvt_agent.validation.synthetic import clean_black_oil_record

# -- matching -------------------------------------------------------------------------


@pytest.mark.parametrize("x, sig", [(0.767, "767"), (1450.0, "145"), (0.000195, "195"),
                                    (9.5e-06, "95"), (237.0, "237"), (0.0, "0")])
def test_value_signature(x: float, sig: str) -> None:
    assert value_signature(x) == sig


@pytest.mark.parametrize("x, ocr", [
    (0.767, "GAS GRAVITY 0.7670"),            # trailing zero
    (0.86, "Z .860"),                         # dropped leading zero
    (0.835, "DENSITY 0,835"),                 # decimal comma
    (1450.0, "Rs 1,450 scf"),                 # thousands separator
    (0.000195, "1.95 x 10-4 1/Bar"),          # printed multiplier
    (0.0133, "1.33E&-02"),                    # garbled exponent marker
    (0.000134, "1.346-04"),                   # the E read as 6
    (0.00572, "S.72E-03"),                    # S for 5
    (0.021, "Q.0210"),                        # Q for 0
    (0.00749, "7. 49F-03"),                   # number split at the decimal point
    (1.361, "1.361-\n117.8"),                 # stray line-end dash
    (111.3, "1l1.3"),                         # retrieval's l -> 1
])
def test_number_found_despite_formatting_and_ocr_noise(x: float, ocr: str) -> None:
    assert appears_in(x, ocr), repair(ocr)


@pytest.mark.parametrize("x, ocr", [(0.747, "0.767 0.756"), (155.8, "135.8"), (1.184, "1.164")])
def test_a_different_digit_is_not_a_match(x: float, ocr: str) -> None:
    assert not appears_in(x, ocr)


def test_words_are_not_turned_into_numbers() -> None:
    assert repair("BUBBLE POINT SEPARATOR 1.2") == "BUBBLE POINT SEPARATOR 1.2"


# -- the rule -------------------------------------------------------------------------


@pytest.fixture(scope="module")
def record():
    """The synthetic record, marked as read by vision (R11 checks vision readings)."""
    rec = clean_black_oil_record()
    for v in rec.values:
        v.provenance.extraction_method = ExtractionMethod.VISION
    return rec


def ocr_of(record, garble: dict[float, str] | None = None):
    """OCR text per page: every value printed as is, except those in
    `garble`, which are printed as given."""
    garble = garble or {}
    pages: dict[int, list[str]] = {}
    for v in record.values:
        pages.setdefault(v.provenance.page, []).append(garble.get(v.value, f"{v.value:g}"))
    return lambda page: " ".join(pages.get(page, []))


def r11(record, ocr):
    return run_checks(record, rules=[r11_ocr_cross_check], ocr=ocr).results


def test_no_findings_when_every_number_is_in_the_ocr(record) -> None:
    assert r11(record, ocr_of(record)) == []


def test_a_misread_is_a_warning_with_a_reread_target(record) -> None:
    i = next(i for i, v in enumerate(record.values) if v.value == 2500.0)  # Pb on p.1
    rec = record.model_copy(deep=True)
    rec.values[i] = rec.values[i].model_copy(update={"value": 2800.0})     # the vision misread
    (finding,) = r11(rec, ocr_of(record))
    assert finding.severity == Severity.WARN and finding.values == (i,)
    assert finding.suggested_action == Action.REREAD_PAGE_VISION
    assert finding.target == {"property": "bubble_point_pressure", "pressure": None}


def test_a_page_whose_ocr_misses_most_values_is_skipped(record) -> None:
    dl_page = max({v.provenance.page for v in record.values},
                  key=lambda p: sum(v.provenance.page == p for v in record.values))
    dl_values = [v.value for v in record.values if v.provenance.page == dl_page]
    garbled = {x: "???" for x in dl_values[: len(dl_values) // 2]}
    (finding,) = r11(record, ocr_of(record, garbled))
    assert finding.severity == Severity.INFO and "R11 skipped this page" in finding.message


def test_r11_needs_ocr_and_vision_readings(record) -> None:
    assert run_checks(record, rules=[r11_ocr_cross_check]).results == []  # no OCR given
    manual_only = replace(DEFAULT_THRESHOLDS, r11_methods=("manual",))
    findings = run_checks(record, manual_only, rules=[r11_ocr_cross_check],
                          ocr=lambda page: "").results
    assert findings == []


def test_a_value_without_a_page_is_not_cross_checked(record) -> None:
    # Baseline output may have page None (schema.Provenance); there is no
    # OCR text to compare it with, and the other pages are checked as usual.
    rec = record.model_copy(deep=True)
    rec.values[0].provenance.page = None
    assert r11(rec, ocr_of(record)) == []
    rec.values[1] = rec.values[1].model_copy(update={"value": rec.values[1].value + 1})
    assert [f.values for f in r11(rec, ocr_of(record))] == [(1,)]
