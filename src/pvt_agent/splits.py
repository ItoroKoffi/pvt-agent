"""
The dev/test split from data/splits.json.

Prompts and rules are tuned on dev reports only; test reports must not be
looked at during development (see CLAUDE.md). Code that reads report
content (PageStore) checks this module before it opens anything.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pvt_agent.paths import SPLITS_PATH

Split = Literal["dev", "test"]


class SplitViolationError(PermissionError):
    """Raised when development code tries to read a test report."""


@dataclass(frozen=True)
class ReportInfo:
    """One report's entry in splits.json."""

    report_id: str  # PDF file stem
    split: Split
    wellbore: str
    document_name: str
    file: str
    sha256: str
    note: str | None = None
    pvt_pages: list[int] = field(default_factory=list)


def load_splits(path: Path = SPLITS_PATH) -> dict[str, ReportInfo]:
    """Read splits.json into {report_id: ReportInfo}."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    reports: dict[str, ReportInfo] = {}
    for split in ("dev", "test"):
        for e in data[split]:
            report_id = Path(e["file"]).stem
            reports[report_id] = ReportInfo(
                report_id=report_id,
                split=split,
                wellbore=e["wellbore"],
                document_name=e["document_name"],
                file=e["file"],
                sha256=e["sha256"],
                note=e.get("note"),
                pvt_pages=e.get("pvt_pages", []),
            )
    return reports


def ids_in(split: Split, path: Path = SPLITS_PATH) -> list[str]:
    """Report ids in one split, in file order."""
    return [r.report_id for r in load_splits(path).values() if r.split == split]
