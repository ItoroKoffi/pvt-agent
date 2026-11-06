#!/usr/bin/env python3
"""
triage_pdfs.py - quick look at downloaded PVT report PDFs before extraction.

For each PDF in a folder (default: data/raw/) it reports:
  - page count
  - average extractable characters per page (PyMuPDF text layer)
  - how many pages have almost no text (< LOW_TEXT_CHARS)
  - whether the PDF looks scanned (average text per page < SCANNED_AVG_CHARS),
    meaning it will need OCR before any text-based extraction
  - counts of PVT keywords (see KEYWORDS below)

Results go to a CSV (default: data/index/triage_batch1.csv) and are printed
as a table. --per-page also writes one row per page, to find where the PVT
data sits in a long document.

Usage:
  python scripts/triage_pdfs.py
  python scripts/triage_pdfs.py data/ocr --picks data/index/picks_batch1.txt \\
      --out data/index/triage_batch1_ocr.csv
  python scripts/triage_pdfs.py data/ocr --picks data/index/picks_batch2.txt \\
      --out data/index/triage_batch2_ocr.csv \\
      --per-page data/index/triage_batch2_ocr_pages.csv

Requires: pymupdf, pandas
"""

from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path

import pandas as pd
import pymupdf  # PyMuPDF (older versions are imported as "fitz")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PDF_DIR = PROJECT_ROOT / "data" / "raw"
DEFAULT_OUT = PROJECT_ROOT / "data" / "index" / "triage_batch1.csv"

# A page with fewer characters than this is treated as having no real text
# layer (just a page number, a stamp, or nothing at all).
LOW_TEXT_CHARS = 100

# A PDF whose average is below this is flagged as "looks scanned". A typed
# report page usually has 1,000+ characters; a scanned page with no OCR
# layer has close to 0.
SCANNED_AVG_CHARS = 200

# Keyword groups to count. Each column counts every phrase in its group.
#  - Spaces and hyphens inside a phrase match any run of spaces, hyphens,
#    slashes or line breaks, so "bubble point" also finds "bubble-point"
#    and "bubble\npoint", and "gas-oil ratio" finds "gas/oil ratio".
#  - Lower-case phrases match in any case.
#  - ALL-CAPS abbreviations (GOR, API) match only in capitals and as whole
#    words, so "API" does not count "rapid" or "capillary".
# Older (1970s-80s) reports often name tests differently: a constant mass
# expansion is "pressure-volume relations" with a "relative volume" column,
# and separator tests are "flash" separations.
KEYWORDS: dict[str, list[str]] = {
    "kw_differential": ["differential"],
    "kw_bubble_or_saturation": ["bubble point", "saturation pressure"],
    "kw_separator": ["separator"],
    "kw_fvf": ["formation volume factor"],
    "kw_solution_gas": ["solution gas"],
    "kw_viscosity": ["viscosity"],
    "kw_cme_or_cce": ["constant mass expansion",
                      "constant composition expansion"],
    "kw_pv_relations": ["pressure-volume relations"],
    "kw_relative_volume": ["relative volume"],
    "kw_flash": ["flash"],
    "kw_gas_oil_ratio": ["gas-oil ratio"],
    "kw_gor": ["GOR"],
    "kw_api": ["API"],
}


def phrase_regex(phrase: str) -> str:
    """Regex for one phrase (see the rules above KEYWORDS)."""
    words = re.split(r"[\s\-]+", phrase)
    body = r"[\s\-/]+".join(map(re.escape, words))
    if phrase.isupper():
        return rf"(?-i:\b{body}\b)"  # case-sensitive, whole word
    return body


def compile_group(phrases: list[str]) -> re.Pattern:
    """One regex for a keyword group."""
    return re.compile("|".join(map(phrase_regex, phrases)), re.IGNORECASE)


KEYWORD_PATTERNS = {col: compile_group(ph) for col, ph in KEYWORDS.items()}


def load_wellbores(pdf_dir: Path) -> dict[str, str]:
    """Map PDF filename -> wellbore, using MANIFEST.csv. OCR'd copies in
    data/ocr/ keep their original file names, so when the folder has no
    manifest of its own, the one in data/raw/ is used."""
    manifest = pdf_dir / "MANIFEST.csv"
    if not manifest.exists():
        manifest = DEFAULT_PDF_DIR / "MANIFEST.csv"
    if not manifest.exists():
        return {}
    with manifest.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    # Use the downloader's own naming rule so the keys match the files on
    # disk. (Running "python scripts/triage_pdfs.py" puts scripts/ on the
    # import path, so this import works without a package.)
    from fetch_sodir_pvt import local_filename
    return {local_filename(r["url"]): r["wellbore"] for r in rows}


def count_keywords(text: str) -> dict[str, int]:
    return {col: len(pat.findall(text)) for col, pat in KEYWORD_PATTERNS.items()}


def page_rows(path: Path) -> list[dict]:
    """One row per page: characters and keyword counts. Used with
    --per-page to find which pages of a long report hold PVT data."""
    rows = []
    with pymupdf.open(path) as doc:
        for n, page in enumerate(doc, start=1):
            text = page.get_text()
            rows.append({"file": path.name, "page": n,
                         "chars": len(re.sub(r"\s", "", text)),
                         **count_keywords(text)})
    return rows


def picked_files(picks: Path) -> set[str]:
    """File names on disk for the document names in a picks file, looked up
    in data/raw/MANIFEST.csv (the documents must already be downloaded)."""
    from fetch_sodir_pvt import local_filename
    names = {l.strip() for l in picks.read_text().splitlines() if l.strip()}
    with (DEFAULT_PDF_DIR / "MANIFEST.csv").open(newline="",
                                                 encoding="utf-8") as fh:
        return {local_filename(r["url"]) for r in csv.DictReader(fh)
                if r["document_name"] in names}


def triage_pdf(path: Path) -> dict:
    """Extract the text layer of one PDF and compute its triage row."""
    with pymupdf.open(path) as doc:
        page_texts = [page.get_text() for page in doc]

    pages = len(page_texts)
    # Count non-whitespace characters, so blank lines and layout padding
    # don't make a near-empty page look full.
    chars = [len(re.sub(r"\s", "", t)) for t in page_texts]
    avg_chars = sum(chars) / pages if pages else 0.0
    full_text = "\n".join(page_texts)

    row = {
        "file": path.name,
        "pages": pages,
        "avg_chars_per_page": round(avg_chars),
        "low_text_pages": sum(c < LOW_TEXT_CHARS for c in chars),
        "looks_scanned": avg_chars < SCANNED_AVG_CHARS,
    }
    row.update(count_keywords(full_text))
    return row


def main() -> None:
    parser = argparse.ArgumentParser(description="Triage PVT report PDFs.")
    parser.add_argument("pdf_dir", nargs="?", type=Path,
                        default=DEFAULT_PDF_DIR,
                        help="folder of PDFs (default: data/raw)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT,
                        help="output CSV (default: data/index/triage_batch1.csv)")
    parser.add_argument("--picks", type=Path,
                        help="only triage the documents named in this picks "
                             "file (e.g. data/index/picks_batch1.txt)")
    parser.add_argument("--per-page", type=Path,
                        help="also write per-page keyword counts to this CSV")
    args = parser.parse_args()

    pdfs = sorted(args.pdf_dir.glob("*.pdf"))
    if args.picks:
        pdfs = [p for p in pdfs if p.name in picked_files(args.picks)]
    if not pdfs:
        raise SystemExit(f"No PDFs found in {args.pdf_dir}")

    if args.per_page:
        pages = pd.DataFrame([r for pdf in pdfs for r in page_rows(pdf)])
        args.per_page.parent.mkdir(parents=True, exist_ok=True)
        pages.to_csv(args.per_page, index=False)
        print(f"Per-page counts ({len(pages)} pages) -> {args.per_page}")

    wellbores = load_wellbores(args.pdf_dir)
    rows = []
    for pdf in pdfs:
        try:
            row = triage_pdf(pdf)
        except Exception as exc:  # a broken PDF shouldn't stop the batch
            print(f"  could not read {pdf.name}: {exc}")
            continue
        rows.append({"wellbore": wellbores.get(pdf.name, ""), **row})

    df = pd.DataFrame(rows).sort_values(["looks_scanned", "wellbore"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(args.out, index=False)

    # Shorter column names for the printed table only; the CSV keeps the
    # full names.
    short = df.rename(columns=lambda c: c.removeprefix("kw_")).rename(
        columns={"avg_chars_per_page": "chars/pg", "low_text_pages": "low_pg",
                 "looks_scanned": "scanned", "bubble_or_saturation": "bubble/sat",
                 "solution_gas": "sol_gas", "cme_or_cce": "cme/cce",
                 "differential": "diff", "separator": "sep",
                 "viscosity": "visc", "pv_relations": "pv_rel",
                 "relative_volume": "rel_vol", "gas_oil_ratio": "g/o_ratio"})
    short["file"] = short["file"].str.slice(0, 45)
    with pd.option_context("display.width", 250, "display.max_rows", None,
                           "display.max_colwidth", None):
        print(short.to_string(index=False))

    print(f"\n{len(df)} PDFs, {int(df['looks_scanned'].sum())} look scanned "
          f"(avg < {SCANNED_AVG_CHARS} chars/page). Saved -> "
          f"{args.out.relative_to(PROJECT_ROOT) if args.out.is_relative_to(PROJECT_ROOT) else args.out}")


if __name__ == "__main__":
    main()
