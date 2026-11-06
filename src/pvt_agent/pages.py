"""
Per-page access to a report: OCR text and rendered page images.

`PageStore` is the one place the rest of the package reads report content
from. It
  - reads page text from the OCR'd PDFs in data/ocr/,
  - returns the PNG for a page from data/pages/<report_id>/page_<n>.png,
    rendering it on first use,
  - refuses test reports (see CLAUDE.md, "the split rule") unless it was
    built with allow_test=True for the final evaluation.

Pages are numbered from 1, as in the labels and provenance.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pymupdf

from pvt_agent.paths import OCR_DIR, PAGES_DIR
from pvt_agent.splits import ReportInfo, SplitViolationError, load_splits

DEFAULT_DPI = 200  # enough for small table digits in a vision model


def render_page(pdf: Path, page: int, out_png: Path, dpi: int = DEFAULT_DPI) -> Path:
    """Render one 1-based page of a PDF to a PNG file and return its path.

    The page is drawn as a viewer shows it, so pages marked as rotated
    (ocrmypdf --rotate-pages) come out upright.
    """
    out_png.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open(pdf) as doc:
        if not 1 <= page <= doc.page_count:
            raise IndexError(f"{pdf.name} has pages 1-{doc.page_count}, not {page}")
        # dpi= scales from PDF points (72 per inch) to the target resolution.
        doc[page - 1].get_pixmap(dpi=dpi).save(out_png)
    return out_png


@dataclass(frozen=True)
class Page:
    """One page of a report."""

    report_id: str
    number: int  # 1-based
    text: str  # OCR text layer, as extracted by PyMuPDF


class PageStore:
    """Read-only access to report pages, with the dev/test guard.

    Args:
        ocr_dir: folder of searchable PDFs named <report_id>.pdf.
        pages_dir: root folder for rendered PNGs.
        splits: {report_id: ReportInfo}; defaults to data/splits.json.
        allow_test: set True only for the final evaluation run.
        dpi: resolution used when a PNG has to be rendered.
    """

    def __init__(
        self,
        ocr_dir: Path = OCR_DIR,
        pages_dir: Path = PAGES_DIR,
        splits: dict[str, ReportInfo] | None = None,
        allow_test: bool = False,
        dpi: int = DEFAULT_DPI,
    ) -> None:
        self.ocr_dir = Path(ocr_dir)
        self.pages_dir = Path(pages_dir)
        self.splits = splits if splits is not None else load_splits()
        self.allow_test = allow_test
        self.dpi = dpi
        self._text_cache: dict[str, list[str]] = {}

    # -- guard ------------------------------------------------------------

    def _check_allowed(self, report_id: str) -> None:
        """Refuse reports that are in the test split, or in no split at all.

        Unlisted reports are refused too, so a new report can't be used for
        tuning before it has been assigned to a split.
        """
        info = self.splits.get(report_id)
        if info is None:
            raise KeyError(f"{report_id!r} is not in data/splits.json")
        if info.split == "test" and not self.allow_test:
            raise SplitViolationError(
                f"{report_id!r} is a TEST report. Tune on dev reports only; "
                "use PageStore(allow_test=True) only for the final evaluation."
            )

    # -- reports ----------------------------------------------------------

    def report_ids(self) -> list[str]:
        """Reports this store may open that also have an OCR'd PDF on disk."""
        return [
            rid for rid, info in self.splits.items()
            if (info.split == "dev" or self.allow_test)
            and (self.ocr_dir / f"{rid}.pdf").exists()
        ]

    def pdf_path(self, report_id: str) -> Path:
        """Path of the OCR'd PDF for a report."""
        self._check_allowed(report_id)
        path = self.ocr_dir / f"{report_id}.pdf"
        if not path.exists():
            raise FileNotFoundError(f"{path} not found; run scripts/ocr_pdfs.py")
        return path

    # -- text -------------------------------------------------------------

    def texts(self, report_id: str) -> list[str]:
        """OCR text of every page (index 0 is page 1). Cached per report."""
        if report_id not in self._text_cache:
            with pymupdf.open(self.pdf_path(report_id)) as doc:
                self._text_cache[report_id] = [p.get_text() for p in doc]
        return self._text_cache[report_id]

    def page_count(self, report_id: str) -> int:
        return len(self.texts(report_id))

    def text(self, report_id: str, page: int) -> str:
        """OCR text of one 1-based page."""
        texts = self.texts(report_id)
        if not 1 <= page <= len(texts):
            raise IndexError(f"{report_id} has pages 1-{len(texts)}, not {page}")
        return texts[page - 1]

    def page(self, report_id: str, page: int) -> Page:
        return Page(report_id, page, self.text(report_id, page))

    def pages(self, report_id: str) -> list[Page]:
        return [Page(report_id, i, t) for i, t in enumerate(self.texts(report_id), start=1)]

    # -- images -----------------------------------------------------------

    def image_path(self, report_id: str, page: int) -> Path:
        """PNG of one 1-based page, rendered from the OCR'd PDF if missing.

        An existing PNG is reused as is, whatever DPI it was rendered at.
        """
        self._check_allowed(report_id)  # before touching even a cached file
        png = self.pages_dir / report_id / f"page_{page}.png"
        if not png.exists():
            render_page(self.pdf_path(report_id), page, png, self.dpi)
        return png
