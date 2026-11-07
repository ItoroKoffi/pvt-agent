"""
Data model for extracted (and hand-labeled) PVT values.

One report gives one `ExtractionRecord`, holding a flat list of `PVTValue`s.
Each value carries its unit as printed, the test it came from and the test
conditions, and `Provenance` that points back to the page and text it was
read from.

How table rows map to values
----------------------------
A table row is stored as several `PVTValue`s that share `test_type`,
`sample_id`, `pressure` and `provenance.table_label`. For example, one row
of a differential liberation (DL) table at 2000 psig gives:

    PVTValue(property=SOLUTION_GOR, value=412, test_type=DL, pressure=2000 psig, ...)
    PVTValue(property=OIL_FVF,      value=1.31, test_type=DL, pressure=2000 psig, ...)
    PVTValue(property=OIL_DENSITY,  value=0.71, test_type=DL, pressure=2000 psig, ...)

So the DL "pressure" column is `PVTValue.pressure`, not a property of its own.
CCE rows work the same way (RELATIVE_VOLUME at each pressure step).

Separator tests reuse OIL_FVF (Bofb) and SOLUTION_GOR (Rsfb) with
test_type=SEPARATOR; the separator stage's pressure and temperature go in
`pressure` and `temperature`.
The same property can appear many times in one report (raw vs. corrected
to separator conditions, several samples, several tests); test_type, basis
and sample_id tell those apart.

These models are the contract for the extractor's JSON output and for the
hand labels in data/labels/, so they reject unknown fields and obviously
broken values early.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = "1.0"


class PVTProperty(StrEnum):
    """Properties the system extracts. Values are the strings used in JSON."""

    RESERVOIR_TEMPERATURE = "reservoir_temperature"
    RESERVOIR_PRESSURE = "reservoir_pressure"
    BUBBLE_POINT_PRESSURE = "bubble_point_pressure"
    SOLUTION_GOR = "solution_gor"  # Rs
    OIL_FVF = "oil_fvf"  # Bo
    OIL_VISCOSITY = "oil_viscosity"
    OIL_DENSITY = "oil_density"
    # Older reports give either °API or a density for stock-tank oil; one
    # property keeps both, and unit_as_printed says which it is.
    STOCK_TANK_API_OR_DENSITY = "stock_tank_api_or_density"
    GAS_GRAVITY = "gas_gravity"
    # Columns found only in some DL tables.
    GAS_FVF = "gas_fvf"  # Bg
    GAS_Z_FACTOR = "gas_z_factor"  # Z
    # CCE ("pressure-volume relations") results.
    RELATIVE_VOLUME = "relative_volume"  # V/Vsat; 1.0 at the bubble point
    OIL_COMPRESSIBILITY = "oil_compressibility"  # co above Pb, if reported


class TestType(StrEnum):
    """The laboratory or field test a value comes from."""

    CCE = "CCE"  # constant composition / mass expansion ("pressure-volume relations")
    DL = "DL"  # differential liberation (vaporization)
    SEPARATOR = "SEPARATOR"  # multi-stage separator test
    FLASH = "FLASH"  # single-stage flash to stock-tank conditions
    DST = "DST"  # field / drill-stem test measurement, not a lab test
    CORRECTED_TO_SEPARATOR = "CORRECTED_TO_SEPARATOR"  # DL data adjusted to separator conditions
    UNKNOWN = "UNKNOWN"


class ExtractionMethod(StrEnum):
    """How a value was read."""

    OCR_TEXT = "ocr_text"  # from the page's OCR text layer
    VISION = "vision"  # from the rendered page image by a vision model
    MANUAL = "manual"  # typed in by a person (hand labels)


# Test types whose values only make sense at a stated pressure: every DL or
# CCE value is measured at one pressure step of the test.
PRESSURE_REQUIRED = {TestType.CCE, TestType.DL, TestType.CORRECTED_TO_SEPARATOR}
# ...except properties that are themselves the test conditions: a bubble
# point found by CCE *is* a pressure, so a `pressure` field would repeat it.
CONDITION_PROPERTIES = {
    PVTProperty.BUBBLE_POINT_PRESSURE,
    PVTProperty.RESERVOIR_PRESSURE,
    PVTProperty.RESERVOIR_TEMPERATURE,
}


class LabelSource(StrEnum):
    """How a final hand label was settled (data/labels/<report_id>.json only)."""

    DOUBLE_READ_AGREED = "double_read_agreed"  # both readers agreed, within rounding
    ADJUDICATED_BY_ITORO = "adjudicated_by_itoro"  # a disagreement Itoro resolved


class _Strict(BaseModel):
    """Base model: unknown fields are errors, so a typo in a label file
    (e.g. "unit" for "unit_as_printed") fails loudly instead of being lost."""

    model_config = ConfigDict(extra="forbid")


class Quantity(_Strict):
    """A number with its unit as printed, e.g. 2000 'psig' or 220 '°F'."""

    value: float = Field(allow_inf_nan=False)
    unit: str = Field(min_length=1)


class Provenance(_Strict):
    """Where a value was found. Enough to reopen the exact page and check it."""

    file: str = Field(min_length=1, description="PDF file name, e.g. 133_07_Reservoir_fluid_study_1.pdf")
    # None only in baseline output whose multi-page reply named no valid
    # page (baselines.common.parse_multi_page): the value is kept, and the
    # scorer counts its provenance as wrong. The agent and the labels always
    # give a page.
    page: int | None = Field(ge=1, description="1-based page number; null if unknown")
    table_label: str | None = Field(default=None, description="table title or number as printed")
    raw_snippet: str = Field(min_length=1, description="text the value was read from, as printed/OCR'd")
    extraction_method: ExtractionMethod
    also_on_pages: list[int] = Field(
        default_factory=list,
        description="other 1-based pages that print the same value, e.g. a footnote restating it",
    )

    @field_validator("also_on_pages")
    @classmethod
    def _pages_are_1_based(cls, pages: list[int]) -> list[int]:
        if any(n < 1 for n in pages):
            raise ValueError("page numbers are 1-based")
        return pages


class PVTValue(_Strict):
    """One extracted number and everything needed to interpret and check it."""

    property: PVTProperty
    # None only for a printed value that can't be read; it must carry the
    # "illegible" flag, so a missing number is never silent.
    value: float | None = Field(allow_inf_nan=False)
    unit_as_printed: str | None = Field(
        default=None,
        description="unit exactly as printed; None if the report prints none (e.g. gas gravity)",
    )
    test_type: TestType = TestType.UNKNOWN
    pressure: Quantity | None = Field(default=None, description="pressure the value applies at")
    temperature: Quantity | None = Field(default=None, description="temperature the value applies at")
    basis: str | None = Field(
        default=None,
        description='free text, e.g. "residual oil at 60 °F", "relative to stock-tank oil"',
    )
    sample_id: str | None = Field(default=None, description="sample / cylinder / bottle id as printed")
    provenance: Provenance
    flags: list[str] = Field(
        default_factory=list,
        description='issues noted during extraction or validation, e.g. "inequality", "ocr_uncertain"',
    )
    label_source: LabelSource | None = Field(
        default=None, description="final labels only: how the value was settled")

    @field_validator("unit_as_printed")
    @classmethod
    def _blank_unit_is_none(cls, unit: str | None) -> str | None:
        # "" and None would otherwise mean the same thing in two ways.
        return unit if unit and unit.strip() else None

    @model_validator(mode="after")
    def _null_value_is_flagged(self) -> PVTValue:
        if self.value is None and "illegible" not in self.flags:
            raise ValueError("value is null: add the flag 'illegible' and say why in basis")
        return self

    @model_validator(mode="after")
    def _pressure_for_stepwise_tests(self) -> PVTValue:
        if (self.test_type in PRESSURE_REQUIRED and self.pressure is None
                and self.property not in CONDITION_PROPERTIES):
            raise ValueError(
                f"{self.test_type.value} values are measured at a pressure step; "
                f"set `pressure` for {self.property.value}"
            )
        return self


class ExtractionRecord(_Strict):
    """All values from one report, plus metadata about the report and run.

    Used both for model output and for hand labels (data/labels/<report_id>.json),
    so the two can be compared field by field.
    """

    schema_version: str = SCHEMA_VERSION
    report_id: str = Field(min_length=1, description="PDF file stem, e.g. 133_07_Reservoir_fluid_study_1")
    wellbore: str | None = None
    document_name: str | None = None
    lab: str | None = Field(default=None, description="laboratory as printed, e.g. Core Laboratories")
    report_date: str | None = Field(default=None, description="date as printed")
    fluid_type: str | None = Field(default=None, description='e.g. "oil", "gas condensate"')
    created_by: str = Field(min_length=1, description='"human:<initials>" or the model id')
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    notes: str | None = None
    values: list[PVTValue] = Field(default_factory=list)

    @model_validator(mode="after")
    def _provenance_matches_report(self) -> ExtractionRecord:
        # Catches values copied from another report's label file.
        for i, v in enumerate(self.values):
            if Path(v.provenance.file).stem != self.report_id:
                raise ValueError(
                    f"values[{i}].provenance.file {v.provenance.file!r} "
                    f"does not belong to report {self.report_id!r}"
                )
        return self

    # -- convenience ------------------------------------------------------

    @classmethod
    def load(cls, path: str | Path) -> ExtractionRecord:
        """Read and validate a record from a JSON file."""
        return cls.model_validate_json(Path(path).read_text(encoding="utf-8"))

    def save(self, path: str | Path) -> None:
        """Write the record as indented JSON."""
        Path(path).write_text(self.model_dump_json(indent=2) + "\n", encoding="utf-8")

    def by_property(self, prop: PVTProperty) -> list[PVTValue]:
        """All values of one property, in report order."""
        return [v for v in self.values if v.property == prop]
