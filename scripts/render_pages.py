#!/usr/bin/env python3
"""
render_pages.py - render PDF pages to PNG images for vision-based extraction.

Each page is written to data/pages/<file_stem>/page_<n>.png, where <n> is
the 1-based page number. 200 DPI is the default: enough for a vision model
to read small table digits on an A4/Letter scan, without huge files.

Pages are rendered as the PDF viewer would show them, so a page that is
marked as rotated (e.g. by `ocrmypdf --rotate-pages` in data/ocr/) comes out
upright. Rendering from data/ocr/ therefore gives deskewed, upright pages;
rendering from data/raw/ gives the scans exactly as filed.

Usage:
  # every page of one report
  python scripts/render_pages.py data/ocr/222_34_10_7_PVT_Analysis_Of_Bottom_Hole_Sample.pdf
  # chosen pages (1-based; ranges and lists allowed)
  python scripts/render_pages.py data/ocr/X.pdf --pages 3-7,12
  # several files, different resolution
  python scripts/render_pages.py data/ocr/*.pdf --pages 1 --dpi 150

Existing PNGs are overwritten. Requires: pymupdf
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pymupdf

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = PROJECT_ROOT / "data" / "pages"


def parse_pages(spec: str | None, page_count: int) -> list[int]:
    """Turn "1-3,7" into [1, 2, 3, 7]. None means every page.
    Page numbers outside the document are an error, not silently dropped."""
    if not spec:
        return list(range(1, page_count + 1))
    pages: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            lo, hi = (int(x) for x in part.split("-", 1))
            pages.update(range(lo, hi + 1))
        else:
            pages.add(int(part))
    bad = [p for p in pages if not 1 <= p <= page_count]
    if bad:
        raise SystemExit(f"Pages {sorted(bad)} are outside 1-{page_count}")
    return sorted(pages)


def render(pdf: Path, pages_spec: str | None, dpi: int, out_root: Path) -> int:
    """Render the chosen pages of one PDF. Returns the number written."""
    out_dir = out_root / pdf.stem
    out_dir.mkdir(parents=True, exist_ok=True)
    with pymupdf.open(pdf) as doc:
        for n in parse_pages(pages_spec, doc.page_count):
            # dpi= scales from PDF points (72 per inch) to the target DPI.
            pix = doc[n - 1].get_pixmap(dpi=dpi)
            pix.save(out_dir / f"page_{n}.png")
        count = len(parse_pages(pages_spec, doc.page_count))
    return count


def main() -> None:
    p = argparse.ArgumentParser(description="Render PDF pages to PNG.")
    p.add_argument("pdfs", nargs="+", type=Path)
    p.add_argument("--pages", help='1-based pages, e.g. "1-3,7" (default: all)')
    p.add_argument("--dpi", type=int, default=200)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT,
                   help="output root (default: data/pages)")
    args = p.parse_args()

    for pdf in args.pdfs:
        n = render(pdf, args.pages, args.dpi, args.out)
        out_dir = args.out / pdf.stem
        size_mb = sum(f.stat().st_size for f in out_dir.glob("*.png")) / 1e6
        print(f"  {n} pages at {args.dpi} DPI -> {out_dir} ({size_mb:.1f} MB)")


if __name__ == "__main__":
    main()
