"""
Page index for the agent's coverage check: which pages hold PVT tables?

The agent finds pages by search, and in dev tuning round 1 it never
extracted two pages of 34/10-7 that hold target values (the p.8 flash
table and the p.6 field/lab bubble points). index_pages() gives it a list
of every page instead, built from the OCR text alone (no LLM call):

  heading       the page's first lines with the report's letterhead removed
  numbers       how many number tokens the OCR text has
  table         numbers >= TABLE_MIN_NUMBERS: looks like a table page
  terms         which kinds of target data the page mentions
  has_targets   table and at least one term: the agent must extract the
                page or skip it with a reason before it submits

Thresholds were set on the two labeled dev reports (34/10-7, 6407/9-1).
Every page with a labeled value has at least 20 number tokens and one of
the terms; TABLE_MIN_NUMBERS = 15 leaves some margin for poorer OCR. The
rule also catches pages without target values (compositions, plots with
OCR'd axis labels, an introduction letter): 4 on 34/10-7 and 6 on
6407/9-1. The agent skips those with a reason after reading the heading,
which costs one tool call each, batched in one step. Plot pages whose OCR
is rotated gibberish have no terms and are left out.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from pvt_agent.retrieval import normalize_text, tokenize

TABLE_MIN_NUMBERS = 15
HEADING_CHARS = 100
# A line that appears on at least this share of a report's pages is
# letterhead ("CORE LABORATORIES / Petroleum Reservoir Engineering"), not
# a heading. Only used for reports with enough pages for the share to mean
# something.
LETTERHEAD_SHARE = 0.4
LETTERHEAD_MIN_PAGES = 5

# Kinds of target data, as regexes on normalize_text() output (lower case,
# whitespace collapsed). The wording comes from the dev reports and the
# older test names in CLAUDE.md ("pressure-volume relations", "flash").
TERMS: dict[str, str] = {
    "bubble point": r"bubble ?p|saturation pressure",
    "relative volume": r"relative vol|pressure.?volume|v/vb|v/vsat",
    "CCE": r"constant (mass|composition) expansion|volumetric data",
    "DL": r"differential|liberat|vapori[sz]ation|depletion",
    "separator/flash": r"separator|flash",
    "viscosity": r"viscosit",
    "Bo": r"formation vol|vol(ume)? fact|relative oil vol",
    "Rs/GOR": r"gas.?oil ratio|gas/oil ratio|solution gas|gas solubility",
    "compressibility": r"compressib",
    "density/gravity": r"densit|gravity|\bapi\b",
    "Z/Bg": r"z.?factor|deviation factor|gas formation",
    "reservoir conditions": r"(reservoir|bottom.?hole|static) (temp|press)",
}


@dataclass(frozen=True)
class PageInfo:
    """What the OCR text says about one page (see the module docstring)."""

    page: int
    heading: str
    numbers: int
    terms: tuple[str, ...]

    @property
    def table(self) -> bool:
        return self.numbers >= TABLE_MIN_NUMBERS

    @property
    def has_targets(self) -> bool:
        return self.table and bool(self.terms)


def _lines(text: str) -> list[str]:
    """Lines with at least one word of three or more letters; drops OCR
    debris such as "-~" or "il" at the top of a page."""
    return [line.strip() for line in text.splitlines()
            if re.search(r"[A-Za-z]{3}", line)]


def index_pages(texts: list[str]) -> list[PageInfo]:
    """PageInfo for every page of a report (texts[0] is page 1)."""
    pages = [_lines(t) for t in texts]
    letterhead: set[str] = set()
    if len(texts) >= LETTERHEAD_MIN_PAGES:
        seen = Counter(line.lower() for lines in pages for line in set(lines))
        letterhead = {line for line, n in seen.items() if n >= LETTERHEAD_SHARE * len(texts)}
    out = []
    for i, (text, lines) in enumerate(zip(texts, pages), start=1):
        heading = " / ".join(line for line in lines if line.lower() not in letterhead)
        numbers = sum(any(c.isdigit() for c in tok) for tok in tokenize(text))
        norm = normalize_text(text)
        terms = tuple(name for name, rx in TERMS.items() if re.search(rx, norm))
        out.append(PageInfo(i, heading[:HEADING_CHARS], numbers, terms))
    return out
