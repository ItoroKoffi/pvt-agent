"""Shared fixtures. Data-dependent tests use DEV reports only."""

from __future__ import annotations

from pathlib import Path

import pytest

from pvt_agent.pages import PageStore
from pvt_agent.paths import OCR_DIR

# Dev reports (data/splits.json). Never put a test report here.
DRAUGEN = "133_07_Reservoir_fluid_study_1"  # 6407/9-1, Core Lab 1984, 16 pages
GULLFAKS = "222_34_10_7_PVT_Analysis_Of_Bottom_Hole_Sample"  # 34/10-7, 22 pages


def _require(report_id: str) -> None:
    if not (OCR_DIR / f"{report_id}.pdf").exists():
        pytest.skip(f"{report_id}.pdf not in data/ocr/; run scripts/ocr_pdfs.py")


@pytest.fixture
def store(tmp_path: Path) -> PageStore:
    """A PageStore over the real data/ocr/ that renders PNGs into a temp
    folder, so tests never write into data/pages/."""
    _require(DRAUGEN)
    _require(GULLFAKS)
    return PageStore(pages_dir=tmp_path / "pages")
