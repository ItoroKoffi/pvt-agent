#!/usr/bin/env python3
"""
results_table.py - the official final results, sized for a terminal.

Prints the headline columns of results/final/overall.csv (clean runs) and
the "all types" rows of results/final/injection.csv (error injection).
It reads the committed files only: nothing is rescored, so the numbers are
exactly the official ones (results/final/README.md explains them).

    python demo/results_table.py
"""

from __future__ import annotations

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FINAL = ROOT / "results" / "final"


def rows(name: str) -> list[dict[str, str]]:
    with (FINAL / name).open(newline="") as f:
        return list(csv.DictReader(f))


def show(title: str, head: list[str], body: list[list[str]], widths: list[int]) -> None:
    """A fixed-width table: first column left-aligned, the rest right-aligned."""
    print(f"\n{title}\n")
    fmt = lambda cells: "  ".join(  # noqa: E731
        (c.ljust(w) if i == 0 else c.rjust(w)) for i, (c, w) in enumerate(zip(cells, widths)))
    print(fmt(head))
    print("  ".join("-" * w for w in widths))
    for r in body:
        print(fmt(r))


def main() -> None:
    clean = rows("overall.csv")
    show("Clean runs: 8 test reports x 3 runs, micro-averaged over 3,198 labeled values (%)",
         ["system", "recall", "precision", "value", "unit", "page", "submitted", "cost/run"],
         [[r["system"], r["recall"], r["precision"], r["value"], r["unit"], r["page"],
           r["submit rate"], r["mean cost / run"]] for r in clean],
         [22, 7, 10, 6, 6, 6, 10, 9])
    inj = [r for r in rows("injection.csv") if r["corruption type"] == "all types"]
    show("Error injection, all corruption types (~10% of first readings corrupted)",
         ["system", "in record", "detected", "detection %", "recoverable", "recovered", "recovery %"],
         [[r["system"], r["in the record"], r["detected"], r["detection rate"], r["recoverable"],
           r["recovered"], r["recovery rate"]] for r in inj],
         [24, 10, 9, 12, 12, 10, 11])
    print("\nSource: results/final/overall.csv and injection.csv (see results/final/README.md)")


if __name__ == "__main__":
    main()
