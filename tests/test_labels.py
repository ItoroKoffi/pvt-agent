"""The label template and JSON Schema stay in sync with the pydantic model."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from pvt_agent.paths import LABELS_DIR, OCR_DIR, PROJECT_ROOT
from pvt_agent.schema import ExtractionMethod, ExtractionRecord
from pvt_agent.splits import load_splits

sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
import check_labels  # noqa: E402  (script module, imported after sys.path change)


def test_template_is_a_valid_record() -> None:
    rec = ExtractionRecord.load(LABELS_DIR / "TEMPLATE.json")
    assert rec.report_id == "REPORT_ID"
    assert all(v.provenance.extraction_method is ExtractionMethod.MANUAL for v in rec.values)


def test_exported_json_schema_is_current() -> None:
    # If this fails, run: python scripts/check_labels.py
    assert check_labels.SCHEMA_PATH.read_text(encoding="utf-8") == check_labels.json_schema_text()


@pytest.mark.data
def test_checker_reports_wrong_name_and_missing_page(tmp_path: Path) -> None:
    # A made-up label for a dev report: right schema, wrong file name and a
    # page beyond the 16-page document. No page content is read.
    rec = ExtractionRecord.load(LABELS_DIR / "TEMPLATE.json")
    rid = "133_07_Reservoir_fluid_study_1"
    data = rec.model_dump(mode="json") | {"report_id": rid}
    for v in data["values"]:
        v["provenance"]["file"] = f"{rid}.pdf"
    data["values"][0]["provenance"]["page"] = 99
    if not (OCR_DIR / f"{rid}.pdf").exists():
        pytest.skip("dev report not in data/ocr/")
    path = tmp_path / "wrong_name.json"
    path.write_text(json.dumps(data))

    problems = check_labels.check(path, load_splits())
    assert any("!= file name" in p for p in problems)
    assert any("page 99 > 16 pages" in p for p in problems)
