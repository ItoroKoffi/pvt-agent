"""Project paths, resolved from this file so they work from any directory."""

from __future__ import annotations

from pathlib import Path

# src/pvt_agent/paths.py -> project root is two levels above src/.
PROJECT_ROOT = Path(__file__).resolve().parents[2]

DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"  # PDFs as downloaded
OCR_DIR = DATA_DIR / "ocr"  # searchable copies, same file names
PAGES_DIR = DATA_DIR / "pages"  # rendered PNGs: <report_id>/page_<n>.png
LABELS_DIR = DATA_DIR / "labels"  # hand labels: <report_id>.json
SPLITS_PATH = DATA_DIR / "splits.json"
RUNS_DIR = PROJECT_ROOT / "runs"  # LLM call logs
ENV_PATH = PROJECT_ROOT / ".env"
