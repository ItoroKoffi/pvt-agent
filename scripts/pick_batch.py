#!/usr/bin/env python3
"""
pick_batch.py - choose a batch of PVT reports to download, by fixed rules.

Inputs (both under data/index/, written by fetch_sodir_pvt.py):
  sodir_pvt_candidates.csv        PVT-like documents from the FactPages index
  sodir_wellbore_exploration.csv  Sodir wellbore table: fluid content
                                  (wlbContent), field, entry year, ...

Rules, in order:
  1. Prefer full lab studies. "Tier A" names say PVT study / PVT analysis /
     bottom hole sample / recombined; "tier B" names only say reservoir
     fluid. Other candidates (e.g. "Res.fluid_analysis_80167") are dropped.
     Field sampling-only reports (name says SAMPLING) are dropped too.
  2. Oil only, by the wellbore's wlbContent (OIL), because document names
     almost never state the fluid. Optionally one GAS/CONDENSATE report is
     added as an out-of-scope test case (--gas-test 1).
  3. Size between --min-mb and --max-mb (default 0.3 to 6 MB).
  4. One report per wellbore (the rule allows up to 2; one gives more
     spread), and at most --max-per-field wellbores from one field.
  Optional: --entered-from YEAR keeps wellbores entered in that year or later.

Tie-breakers, so the result is deterministic:
  - Within a wellbore: tier A before B, single-test reports before reports
    covering several DSTs, then the smallest file.
  - Across wellbores: tier A first, then wellbores on a named field (Sodir
    wlbField set) before undeveloped discoveries, then the smallest file,
    then the wellbore name.
  These tie-breakers were written to reproduce the batch 1 that was first
  picked by hand under rules 1-4; `--check data/index/picks_batch1.txt`
  confirms that they do.

Usage:
  # Batch 1: 9 oil + 1 gas-condensate test case
  python scripts/pick_batch.py --n-oil 9 --gas-test 1 \\
      --out data/index/picks_batch1.txt
  # Batch 2: up to 5 oil reports from wellbores entered 2000 or later,
  # leaving out anything already in batch 1
  python scripts/pick_batch.py --n-oil 5 --entered-from 2000 \\
      --exclude data/index/picks_batch1.txt --out data/index/picks_batch2.txt
  # Compare a picks file with what the rules choose
  python scripts/pick_batch.py --n-oil 9 --gas-test 1 \\
      --check data/index/picks_batch1.txt

Requires: pandas
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
INDEX_DIR = PROJECT_ROOT / "data" / "index"
CANDIDATES_CSV = INDEX_DIR / "sodir_pvt_candidates.csv"
WELLBORE_CSV = INDEX_DIR / "sodir_wellbore_exploration.csv"

# Any run of separators between words in a document name.
SEP = r"[\s_.-]*"
TIER_A = re.compile(
    rf"pvt{SEP}stud|pvt{SEP}analys|bottom{SEP}hole{SEP}sampl|recombined", re.I)
TIER_B = re.compile(rf"reservoir{SEP}fluid", re.I)
SAMPLING_ONLY = re.compile(r"sampling", re.I)
# Names covering several tests, e.g. "DST_Nos_1_and_4", "DST_6C-7-8-9".
MULTI_TEST = re.compile(r"_and_|(?<![a-z])nos(?![a-z])|dst_\d+[a-z]?-\d", re.I)


def load_table(entered_from: int | None) -> pd.DataFrame:
    """Candidates with the wellbore's fluid content, field and entry year."""
    cand = pd.read_csv(CANDIDATES_CSV)
    wells = pd.read_csv(WELLBORE_CSV, encoding="utf-8-sig", usecols=[
        "wlbWellboreName", "wlbContent", "wlbField", "wlbDiscovery",
        "wlbEntryYear"])
    df = cand.merge(wells, left_on="wlbName", right_on="wlbWellboreName",
                    how="left")

    # Field used for the per-field cap: the producing field if there is one,
    # otherwise the discovery it belongs to.
    df["field_group"] = df["wlbField"].fillna(df["wlbDiscovery"]).fillna(
        df["wlbName"])
    df["has_field"] = df["wlbField"].notna()

    name = df["wlbDocumentName"]
    df["tier"] = name.map(lambda n: "A" if TIER_A.search(n)
                          else "B" if TIER_B.search(n) else None)
    df["multi_test"] = name.str.contains(MULTI_TEST)

    keep = (df["tier"].notna()
            & ~name.str.contains(SAMPLING_ONLY)
            & df["wlbContent"].isin(["OIL", "GAS/CONDENSATE"]))
    if entered_from is not None:
        keep &= df["wlbEntryYear"] >= entered_from
    return df[keep]


def best_per_wellbore(df: pd.DataFrame) -> pd.DataFrame:
    """One document per wellbore, using the within-wellbore tie-breakers."""
    ordered = df.sort_values(["wlbName", "tier", "multi_test",
                              "wlbDocumentSize", "wlbDocumentName"])
    return ordered.groupby("wlbName", as_index=False).head(1)


def select(df: pd.DataFrame, n: int, max_per_field: int) -> pd.DataFrame:
    """Greedy pick of n wellbores in ranking order, with the field cap."""
    ranked = best_per_wellbore(df).assign(no_field=lambda d: ~d["has_field"])
    ranked = ranked.sort_values(["tier", "no_field", "wlbDocumentSize",
                                 "wlbName"])
    chosen, per_field = [], {}
    for _, row in ranked.iterrows():
        if len(chosen) == n:
            break
        if per_field.get(row["field_group"], 0) >= max_per_field:
            continue
        per_field[row["field_group"]] = per_field.get(row["field_group"], 0) + 1
        chosen.append(row)
    return pd.DataFrame(chosen)


def reason(row: pd.Series) -> str:
    """One-line reason, built from the rule that let the row in."""
    kind = ("full lab study (PVT / bottom hole / recombined)" if row["tier"] == "A"
            else "reservoir fluid study")
    fluid = ("OUT-OF-SCOPE TEST CASE, gas/condensate"
             if row["wlbContent"] == "GAS/CONDENSATE" else "oil")
    return (f"{kind}; {fluid}; field {row['field_group']}; "
            f"entered {int(row['wlbEntryYear'])}; {row['size_mb']:.2f} MB")


def read_names(path: Path) -> list[str]:
    return [l.strip() for l in path.read_text().splitlines() if l.strip()]


def main() -> None:
    p = argparse.ArgumentParser(description="Pick a batch of PVT reports.")
    p.add_argument("--n-oil", type=int, default=9)
    p.add_argument("--gas-test", type=int, default=0, choices=[0, 1],
                   help="add one gas-condensate report as a test case")
    p.add_argument("--min-mb", type=float, default=0.3)
    p.add_argument("--max-mb", type=float, default=6.0)
    p.add_argument("--max-per-field", type=int, default=3)
    p.add_argument("--entered-from", type=int, help="minimum wlbEntryYear")
    p.add_argument("--exclude", type=Path, nargs="*", default=[],
                   help="picks files whose documents and wellbores to skip")
    p.add_argument("--out", type=Path, help="write chosen names here")
    p.add_argument("--check", type=Path,
                   help="compare this picks file with the rule-based picks")
    args = p.parse_args()

    df = load_table(args.entered_from)
    df = df[df["size_mb"].between(args.min_mb, args.max_mb)]

    # Leave out wellbores already used in earlier batches.
    excluded = {n for f in args.exclude for n in read_names(f)}
    cand = pd.read_csv(CANDIDATES_CSV)
    used_wells = set(cand.loc[cand["wlbDocumentName"].isin(excluded),
                              "wlbName"])
    df = df[~df["wlbName"].isin(used_wells)]

    oil = select(df[df["wlbContent"] == "OIL"], args.n_oil, args.max_per_field)
    gas = select(df[df["wlbContent"] == "GAS/CONDENSATE"], args.gas_test,
                 args.max_per_field)
    picks = pd.concat([oil, gas])

    print(f"Eligible: {df['wlbName'].nunique()} wellbores "
          f"({(df['wlbContent'] == 'OIL').sum()} oil documents). "
          f"Picked {len(picks)}.")
    for _, row in picks.iterrows():
        print(f"  {row['wlbName']:<10} {row['wlbDocumentName']}\n"
              f"             -> {reason(row)}")

    names = picks["wlbDocumentName"].tolist() if len(picks) else []
    if args.out:
        if not names:
            print(f"Nothing picked; {args.out} not written.")
        else:
            args.out.write_text("\n".join(names) + "\n")
            print(f"Saved -> {args.out}")

    if args.check:
        expected = set(read_names(args.check))
        missing, extra = expected - set(names), set(names) - expected
        if not missing and not extra:
            print(f"Check OK: rules reproduce {args.check} exactly.")
        else:
            print(f"Check FAILED vs {args.check}:")
            for n in sorted(missing):
                print(f"  in file, not picked by rules: {n}")
            for n in sorted(extra):
                print(f"  picked by rules, not in file: {n}")
            sys.exit(1)


if __name__ == "__main__":
    main()
