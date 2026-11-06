#!/usr/bin/env python3
"""
fetch_sodir_pvt.py - find (and optionally download) PVT lab reports from
Sodir FactPages, for the pvt-agent project (CSC 7700).

Two modes:

  1. Discovery (default, no flags)
       python scripts/fetch_sodir_pvt.py
     - Downloads the full FactPages wellbore documents index as CSV
       -> data/index/sodir_wellbore_documents.csv
     - Keeps rows whose document name looks like a PVT / reservoir fluid report
       -> data/index/sodir_pvt_candidates.csv
     - Downloads the exploration wellbore table (fluid content, field,
       entry year), used by scripts/pick_batch.py
       -> data/index/sodir_wellbore_exploration.csv
     - Prints a count and a table (wellbore, document name, size in MB).
     - Downloads NO PDFs. Pick what you want from the table, then use mode 2.

  2. Download
       python scripts/fetch_sodir_pvt.py --download NAME [NAME ...]
       python scripts/fetch_sodir_pvt.py --download @my_picks.txt
     - NAME is a value from the "document name" column (wlbDocumentName).
       "@file" reads one name per line from a text file.
     - Saves each PDF to data/raw/, waiting 2 seconds between requests.
     - Writes data/raw/MANIFEST.csv (wellbore, document name, URL, size,
       sha256, download date). Re-running adds to the manifest, and files
       already on disk are not fetched again.

Data source: Sodir (Norwegian Offshore Directorate) FactPages, under the
Norwegian Licence for Open Government Data (NLOD) 2.0. See data/README.md.

Requires: requests, pandas
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

import pandas as pd
import requests

# ---------------------------------------------------------------------------
# Paths and constants
# ---------------------------------------------------------------------------

# Paths are resolved from the project root (the parent of scripts/), so the
# script works no matter which directory you run it from.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
INDEX_DIR = PROJECT_ROOT / "data" / "index"
RAW_DIR = PROJECT_ROOT / "data" / "raw"

INDEX_CSV = INDEX_DIR / "sodir_wellbore_documents.csv"
CANDIDATES_CSV = INDEX_DIR / "sodir_pvt_candidates.csv"
WELLBORE_CSV = INDEX_DIR / "sodir_wellbore_exploration.csv"
MANIFEST_CSV = RAW_DIR / "MANIFEST.csv"


def tableview_csv_url(table: str) -> str:
    """URL of a FactPages table view rendered as CSV (all rows, not just
    the first 100)."""
    return (
        "https://factpages.sodir.no/public?/Factpages/external/tableview/"
        f"{table}&rs:Command=Render&rc:Toolbar=false&rc:Parameters=f"
        "&IpAddress=not_used&CultureCode=en&rs:Format=CSV&Top100=false"
    )


# Wellbore documents index, and the exploration wellbore table (one row per
# exploration wellbore, with wlbContent, wlbField, wlbEntryYear, ...).
INDEX_URL = tableview_csv_url("wellbore_document")
WELLBORE_URL = tableview_csv_url("wellbore_exploration_all")

# Seconds to wait between PDF requests, to be polite to the server.
DOWNLOAD_DELAY_S = 2.0

# Identify ourselves honestly. No personal contact details are included.
HEADERS = {"User-Agent": "pvt-agent/0.1 (academic research script, CSC 7700)"}

# Column names used by the FactPages CSV.
COL_WELLBORE = "wlbName"
COL_DOC_NAME = "wlbDocumentName"
COL_DOC_URL = "wlbDocumentUrl"
COL_DOC_SIZE = "wlbDocumentSize"  # reported in kilobytes (KiB)
COL_DOC_TYPE = "wlbDocumentType"

# Keyword filter on the document name. Document names use underscores,
# hyphens or spaces between words (e.g. "PVT_Study_Report_DST3A",
# "Reservoir_Fluid_Study", "PVT_STUDY_OF_BOTTOM_HOLE_SAMPLE"), so "[\s_-]*"
# lets a multi-word keyword match whatever separator was used.
#   "fluid analys"  covers analysis / analyses
#   "bottom hole sampl" covers sample / samples / sampling
#   "recombin" covers recombined / recombination
PVT_PATTERN = re.compile(
    r"pvt"
    r"|fluid[\s_-]*analys"
    r"|bottom[\s_-]*hole[\s_-]*sampl"
    r"|recombin"
    r"|reservoir[\s_-]*fluid",
    re.IGNORECASE,
)

MANIFEST_FIELDS = [
    "wellbore",
    "document_name",
    "url",
    "size_bytes",
    "sha256",
    "download_date",
]


# ---------------------------------------------------------------------------
# Step 1: download the full documents index
# ---------------------------------------------------------------------------

def download_index() -> pd.DataFrame:
    """Fetch the FactPages wellbore documents index, save it, and load it."""
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    print("Downloading wellbore documents index from Sodir FactPages ...")
    resp = requests.get(INDEX_URL, headers=HEADERS, timeout=180)
    resp.raise_for_status()

    # FactPages sometimes answers with an HTML error page and status 200, so
    # check that what came back looks like the CSV we expect.
    if COL_DOC_NAME.encode() not in resp.content[:2000]:
        sys.exit("Error: the response does not look like the documents CSV.")

    INDEX_CSV.write_bytes(resp.content)
    print(f"  saved {len(resp.content) / 1e6:.1f} MB -> {rel(INDEX_CSV)}")
    return load_index()


def download_wellbore_table() -> None:
    """Fetch the exploration wellbore table. Document names rarely say
    whether a fluid is oil or gas; this table's wlbContent column does."""
    print("Downloading exploration wellbore table ...")
    resp = requests.get(WELLBORE_URL, headers=HEADERS, timeout=180)
    resp.raise_for_status()
    if b"wlbContent" not in resp.content[:5000]:
        sys.exit("Error: the response does not look like the wellbore CSV.")
    WELLBORE_CSV.write_bytes(resp.content)
    print(f"  saved {len(resp.content) / 1e6:.1f} MB -> {rel(WELLBORE_CSV)}")


def load_index() -> pd.DataFrame:
    """Read the saved index CSV. The file starts with a UTF-8 byte-order
    mark; 'utf-8-sig' strips it so the first column is named 'wlbName'
    instead of having an invisible character in front of it."""
    return pd.read_csv(INDEX_CSV, encoding="utf-8-sig")


# ---------------------------------------------------------------------------
# Step 2: filter to PVT candidates and print a summary
# ---------------------------------------------------------------------------

def filter_pvt_candidates(index: pd.DataFrame) -> pd.DataFrame:
    """Keep rows whose document name matches PVT_PATTERN, save them, and
    return them sorted by wellbore and name."""
    mask = index[COL_DOC_NAME].str.contains(PVT_PATTERN, na=False)
    candidates = index[mask].copy()

    # Sizes in the index are KiB; add a MB column for easier reading.
    candidates["size_mb"] = (candidates[COL_DOC_SIZE] / 1024).round(2)
    candidates = candidates.sort_values([COL_WELLBORE, COL_DOC_NAME])

    candidates.to_csv(CANDIDATES_CSV, index=False)
    return candidates


def print_summary(index: pd.DataFrame, candidates: pd.DataFrame) -> None:
    """Print the candidate count and a wellbore / name / size table."""
    print()
    print(f"{len(candidates)} PVT candidate documents "
          f"(out of {len(index)} in the index), "
          f"{candidates[COL_WELLBORE].nunique()} wellbores, "
          f"{candidates['size_mb'].sum():.0f} MB in total.")
    print(f"Saved -> {rel(CANDIDATES_CSV)}")
    print()

    table = candidates[[COL_WELLBORE, COL_DOC_NAME, "size_mb"]].rename(
        columns={
            COL_WELLBORE: "wellbore",
            COL_DOC_NAME: "document name",
            "size_mb": "size (MB)",
        }
    )
    with pd.option_context("display.max_rows", None,
                           "display.max_colwidth", None,
                           "display.width", 200):
        print(table.to_string(index=False))

    print()
    print("No PDFs were downloaded. To fetch some, run for example:")
    example = candidates[COL_DOC_NAME].iloc[0] if len(candidates) else "NAME"
    print(f'  python scripts/fetch_sodir_pvt.py --download "{example}"')


# ---------------------------------------------------------------------------
# Step 4: download selected PDFs and keep a manifest
# ---------------------------------------------------------------------------

def local_filename(url: str) -> str:
    """Build a safe local filename from the last part of the document URL.
    URLs are unique in the index (document names are not quite), so this
    avoids two documents overwriting each other. Characters other than
    letters, digits, '.', '_', '-', '(' and ')' become '_'."""
    name = unquote(Path(urlparse(url).path).name)
    return re.sub(r"[^A-Za-z0-9._()\-]", "_", name)


def sha256_of(path: Path) -> str:
    """SHA-256 of a file, read in 1 MiB chunks so large PDFs don't fill RAM."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch_pdf(url: str, dest: Path) -> None:
    """Stream one PDF to disk. It is written to a .part file first and
    renamed at the end, so an interrupted download never leaves a
    half-written file that looks complete."""
    tmp = dest.with_suffix(dest.suffix + ".part")
    with requests.get(url, headers=HEADERS, stream=True, timeout=300) as resp:
        resp.raise_for_status()
        with tmp.open("wb") as fh:
            for chunk in resp.iter_content(chunk_size=1 << 16):
                fh.write(chunk)
    tmp.replace(dest)


def read_manifest() -> dict[str, dict]:
    """Load the existing manifest, keyed by URL, so re-runs add to it."""
    if not MANIFEST_CSV.exists():
        return {}
    with MANIFEST_CSV.open(newline="", encoding="utf-8") as fh:
        return {row["url"]: row for row in csv.DictReader(fh)}


def write_manifest(rows: dict[str, dict]) -> None:
    """Write the manifest sorted by wellbore, then document name."""
    ordered = sorted(rows.values(),
                     key=lambda r: (r["wellbore"], r["document_name"]))
    with MANIFEST_CSV.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=MANIFEST_FIELDS)
        writer.writeheader()
        writer.writerows(ordered)


def download_documents(names: list[str]) -> int:
    """Download the named documents into data/raw/ and update the manifest.
    Returns the number of names that failed or were not found."""
    # Reuse the saved index if we have one; otherwise fetch it first.
    index = load_index() if INDEX_CSV.exists() else download_index()
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    manifest = read_manifest()

    # Look names up in the full index (not only the candidates), so any
    # document can be fetched. Leading/trailing spaces are ignored.
    wanted = list(dict.fromkeys(n.strip() for n in names if n.strip()))
    rows = index[index[COL_DOC_NAME].isin(wanted)]

    missing = [n for n in wanted if n not in set(rows[COL_DOC_NAME])]
    for name in missing:
        print(f"  NOT FOUND in index: {name}")

    failures = len(missing)
    first_request = True

    for _, row in rows.iterrows():
        url = row[COL_DOC_URL]
        dest = RAW_DIR / local_filename(url)
        label = f"{row[COL_WELLBORE]}  {row[COL_DOC_NAME]}"

        if dest.exists():
            # Already downloaded: no request needed, just make sure it is
            # in the manifest.
            print(f"  already on disk, skipping: {label}")
        else:
            # Wait between requests (not before the first one).
            if not first_request:
                time.sleep(DOWNLOAD_DELAY_S)
            first_request = False

            print(f"  downloading ({row[COL_DOC_SIZE] / 1024:.1f} MB): {label}")
            try:
                fetch_pdf(url, dest)
            except requests.RequestException as exc:
                print(f"    FAILED: {exc}")
                failures += 1
                continue

        # Keep the date of the first download when a file is seen again.
        previous = manifest.get(url, {})
        manifest[url] = {
            "wellbore": row[COL_WELLBORE],
            "document_name": row[COL_DOC_NAME],
            "url": url,
            "size_bytes": dest.stat().st_size,
            "sha256": sha256_of(dest),
            "download_date": previous.get("download_date")
                             or datetime.now(timezone.utc).date().isoformat(),
        }

    write_manifest(manifest)
    print(f"\nManifest: {len(manifest)} documents -> {rel(MANIFEST_CSV)}")
    return failures


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def rel(path: Path) -> str:
    """Path relative to the project root, for shorter log lines."""
    return str(path.relative_to(PROJECT_ROOT))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Find PVT reports in the Sodir FactPages wellbore "
                    "documents index, and optionally download chosen ones.",
        fromfile_prefix_chars="@",  # lets "--download @picks.txt" work
    )
    parser.add_argument(
        "--download",
        nargs="+",
        metavar="NAME",
        help="document names (wlbDocumentName) to download into data/raw/; "
             "use @file.txt for a file with one name per line",
    )
    args = parser.parse_args()

    if args.download:
        failures = download_documents(args.download)
        sys.exit(1 if failures else 0)

    # Default: discovery only. Steps 1 and 2, then stop (step 3).
    index = download_index()
    download_wellbore_table()
    candidates = filter_pvt_candidates(index)
    print_summary(index, candidates)


if __name__ == "__main__":
    main()
