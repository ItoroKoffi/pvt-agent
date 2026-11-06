#!/usr/bin/env python3
"""
ocr_pdfs.py - add a searchable text layer to scanned PDFs with OCRmyPDF.

Reads every PDF in an input folder (default: data/raw/) and writes a copy
with the same file name to an output folder (default: data/ocr/).

  --skip-text   pages that already have text are copied as they are; only
                image-only pages are OCR'd. This keeps the vendors' existing
                OCR (e.g. Iron Mountain, Acrobat Paper Capture) untouched.
  --rotate-pages / --deskew
                fix sideways and slightly tilted scans before OCR, which
                helps a lot with tables.
  --output-type pdf
                a plain PDF, not PDF/A; PDF/A conversion is slow and can
                fail on odd scans, and we only need the text layer.

Pages over MAX_OCR_PAGE_AREA (fold-out log strips) are copied without OCR.
Files already in the output folder are skipped unless --force is given.

Usage:
  python scripts/ocr_pdfs.py
  python scripts/ocr_pdfs.py data/raw data/ocr --lang eng --force

Requires the ocrmypdf and tesseract command-line tools
(macOS: brew install ocrmypdf tesseract).
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pymupdf

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_IN = PROJECT_ROOT / "data" / "raw"
DEFAULT_OUT = PROJECT_ROOT / "data" / "ocr"

# ocrmypdf exit codes worth naming (see `ocrmypdf --help`).
EXIT_OK = 0
EXIT_ALREADY_DONE_OCR = 6   # only without --skip-text; listed for clarity


# Pages larger than this area (in PDF points squared; an A4 page is about
# 0.5 million) are left out of OCR and copied through unchanged. Completion
# reports include fold-out log strips several metres long that crash
# Tesseract (images over 2 GB) and hold no PVT tables anyway.
MAX_OCR_PAGE_AREA = 2_000_000  # about 4 A4 pages


def oversized_pages(pdf: Path) -> tuple[list[int], int]:
    """1-based numbers of pages too large to OCR, and the page count."""
    with pymupdf.open(pdf) as doc:
        big = [n for n, page in enumerate(doc, start=1)
               if page.rect.width * page.rect.height > MAX_OCR_PAGE_AREA]
        return big, doc.page_count


def page_ranges(pages: list[int]) -> str:
    """[1, 2, 3, 7, 9, 10] -> "1-3,7,9-10" (the format of ocrmypdf --pages)."""
    out, start = [], None
    for i, n in enumerate(pages):
        if start is None:
            start = n
        if i + 1 == len(pages) or pages[i + 1] != n + 1:
            out.append(f"{start}-{n}" if n != start else str(n))
            start = None
    return ",".join(out)


def ocr_one(src: Path, dest: Path, lang: str, jobs: int,
            skip_pages: list[int], page_count: int) -> tuple[int, str]:
    """Run ocrmypdf on one file. Returns (exit code, first error line)."""
    limit = []
    if skip_pages:
        keep = [n for n in range(1, page_count + 1) if n not in skip_pages]
        limit = ["--pages", page_ranges(keep)]
    cmd = [
        "ocrmypdf",
        "--skip-text",
        "--rotate-pages",
        "--deskew",
        # Fold-out log strips can be 50,000+ pixels tall, past Tesseract's
        # size limit. This shrinks only the image sent to OCR; the page
        # itself keeps its full resolution.
        "--tesseract-downsample-large-images",
        "--output-type", "pdf",
        "--language", lang,
        "--jobs", str(jobs),
        "--quiet",
        *limit,
        str(src), str(dest),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    # The last stderr line is often just the exception name, so report the
    # first line that mentions an error, which names the page and cause.
    lines = proc.stderr.strip().splitlines()
    errors = [l for l in lines if "error" in l.lower()]
    return proc.returncode, (errors or lines or [""])[0].strip()


def main() -> None:
    p = argparse.ArgumentParser(description="OCR scanned PDFs with OCRmyPDF.")
    p.add_argument("in_dir", nargs="?", type=Path, default=DEFAULT_IN)
    p.add_argument("out_dir", nargs="?", type=Path, default=DEFAULT_OUT)
    p.add_argument("--lang", default="eng",
                   help="Tesseract language(s), e.g. eng or eng+nor")
    p.add_argument("--jobs", type=int, default=4, help="parallel pages")
    p.add_argument("--force", action="store_true",
                   help="redo files that already exist in out_dir")
    args = p.parse_args()

    if shutil.which("ocrmypdf") is None:
        sys.exit("ocrmypdf not found. Install it with: "
                 "brew install ocrmypdf tesseract")

    pdfs = sorted(args.in_dir.glob("*.pdf"))
    if not pdfs:
        sys.exit(f"No PDFs found in {args.in_dir}")
    args.out_dir.mkdir(parents=True, exist_ok=True)

    failures = 0
    for src in pdfs:
        dest = args.out_dir / src.name
        if dest.exists() and not args.force:
            print(f"  exists, skipping: {src.name}")
            continue

        skip, page_count = oversized_pages(src)
        start = time.monotonic()
        code, msg = ocr_one(src, dest, args.lang, args.jobs, skip, page_count)
        secs = time.monotonic() - start
        if code == EXIT_OK:
            print(f"  OCR done ({secs:5.1f}s): {src.name}")
            if skip:
                print(f"    oversized pages not OCR'd: {page_ranges(skip)}")
        else:
            failures += 1
            dest.unlink(missing_ok=True)  # don't leave a partial file
            print(f"  FAILED (exit {code}, {secs:.1f}s): {src.name}\n"
                  f"    {msg}")

    print(f"\n{len(pdfs) - failures}/{len(pdfs)} PDFs in {args.out_dir}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
