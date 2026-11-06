"""Validation rules of pvt_agent.schema.

The numbers below are made up; they are not from any report.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from pvt_agent import schema
from pvt_agent.schema import ExtractionMethod, ExtractionRecord, PVTProperty, PVTValue

# Imported via the module: a name starting with "Test" at module level would
# make pytest try to collect the enum as a test class.
TT = schema.TestType

REPORT = "example_report"


def provenance(**overrides) -> dict:
    p = {
        "file": f"{REPORT}.pdf",
        "page": 3,
        "table_label": "Table 2",
        "raw_snippet": "1000   1.234",
        "extraction_method": "ocr_text",
    }
    return p | overrides


def dl_value(**overrides) -> dict:
    v = {
        "property": "oil_fvf",
        "value": 1.234,
        "unit_as_printed": "bbl/bbl",
        "test_type": "DL",
        "pressure": {"value": 1000, "unit": "psig"},
        "provenance": provenance(),
    }
    return v | overrides


def record(values: list[dict]) -> dict:
    return {"report_id": REPORT, "created_by": "human:test", "values": values}


def test_valid_record_parses_enums_and_nested_models() -> None:
    rec = ExtractionRecord.model_validate(record([dl_value()]))
    v = rec.values[0]
    assert v.property is PVTProperty.OIL_FVF
    assert v.test_type is TT.DL
    assert v.pressure is not None and v.pressure.unit == "psig"
    assert v.provenance.extraction_method is ExtractionMethod.OCR_TEXT
    assert rec.by_property(PVTProperty.OIL_FVF) == [v]


def test_json_round_trip(tmp_path: Path) -> None:
    rec = ExtractionRecord.model_validate(record([dl_value()]))
    path = tmp_path / "rec.json"
    rec.save(path)
    assert ExtractionRecord.load(path) == rec
    # Enums are written as their plain string values.
    assert json.loads(path.read_text())["values"][0]["test_type"] == "DL"


@pytest.mark.parametrize(
    "bad_value, message",
    [
        (dl_value(unit="bbl/bbl"), "Extra inputs are not permitted"),  # typo'd field
        (dl_value(property="bo"), "property"),  # not an enum value
        (dl_value(value=float("nan")), "finite"),
        (dl_value(provenance=provenance(page=0)), "greater than or equal to 1"),
        (dl_value(provenance=provenance(raw_snippet="")), "raw_snippet"),
        (dl_value(provenance=provenance(extraction_method="guess")), "extraction_method"),
        (dl_value(pressure=None), "pressure step"),  # DL value without pressure
    ],
)
def test_invalid_values_are_rejected(bad_value: dict, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        ExtractionRecord.model_validate(record([bad_value]))


def test_pressure_optional_outside_stepwise_tests() -> None:
    # A gas gravity from a flash test has no pressure step and no unit.
    v = PVTValue.model_validate(
        dl_value(property="gas_gravity", value=0.8, unit_as_printed="",
                 test_type="FLASH", pressure=None)
    )
    assert v.pressure is None
    assert v.unit_as_printed is None  # blank unit normalised to None


def test_bubble_point_from_cce_needs_no_pressure_field() -> None:
    # The bubble point is itself the pressure; repeating it isn't required.
    v = PVTValue.model_validate(
        dl_value(property="bubble_point_pressure", value=2000, unit_as_printed="psig",
                 test_type="CCE", pressure=None))
    assert v.pressure is None


def test_provenance_must_belong_to_the_report() -> None:
    other = dl_value(provenance=provenance(file="another_report.pdf"))
    with pytest.raises(ValidationError, match="does not belong"):
        ExtractionRecord.model_validate(record([other]))


def test_empty_record_is_valid() -> None:
    rec = ExtractionRecord.model_validate(record([]))
    assert rec.values == [] and rec.schema_version == "1.0"
