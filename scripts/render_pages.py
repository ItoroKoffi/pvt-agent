#!/usr/bin/env python3
"""
render_pages.py - render PDF pages to PNG images for vision-based extraction.

Each page is written to data/pages/<file_stem>/page_<n>.png, where <n> is
the 1-based page number. 200 DPI is the default: enough for a vision model
to read small table digits on an A4/Letter scan, without huge files.

The rendering itself is pvt_agent.pages.render_page, which PageStore also
uses when a PNG is missing, so both give identical images.

Pages are rendered as the PDF viewer would show them, so a page that is
marked as rotated (e.g. by `ocrmypdf --rotate-pages` in data/ocr/) comes out
upright. Rendering from data/ocr/ therefore gives deskewed, upright pages;
rendering from data/raw/ gives the scans exactly as filed.

This script does not check the dev/test split: it is a data-preparation
tool. Don't open the PNGs of test reports during development.

Usage:
  # every page of one report
  python scripts/render_pages.py data/ocr/222_34_10_7_PVT_Analysis_Of_Bottom_Hole_Sample.pdf
  # chosen pages (1-based; ranges and lists allowed)
  python scripts/render_pages.py data/ocr/X.pdf --pages 3-7,12
  # several files, different resolution
  python scripts/render_pages.py data/ocr/*.pdf --pages 1 --dpi 150

Existing PNGs are overwritten. Requires: the pvt_agent package
(pip install -e .), which brings pymupdf.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pymupdf

from pvt_agent.pages import DEFAULT_DPI, render_page
from pvt_agent.paths import PAGES_DIR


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


def main() -> None:
    p = argparse.ArgumentParser(description="Render PDF pages to PNG.")
    p.add_argument("pdfs", nargs="+", type=Path)
    p.add_argument("--pages", help='1-based pages, e.g. "1-3,7" (default: all)')
    p.add_argument("--dpi", type=int, default=DEFAULT_DPI)
    p.add_argument("--out", type=Path, default=PAGES_DIR,
                   help="output root (default: data/pages)")
    args = p.parse_args()

    for pdf in args.pdfs:
        with pymupdf.open(pdf) as doc:
            pages = parse_pages(args.pages, doc.page_count)
        out_dir = args.out / pdf.stem
        for n in pages:
            render_page(pdf, n, out_dir / f"page_{n}.png", args.dpi)
        size_mb = sum(f.stat().st_size for f in out_dir.glob("*.png")) / 1e6
        print(f"  {len(pages)} pages at {args.dpi} DPI -> {out_dir} ({size_mb:.1f} MB)")


if __name__ == "__main__":
    main()
