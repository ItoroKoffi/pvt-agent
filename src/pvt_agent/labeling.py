"""
Double-read labeling: two independent transcriptions of each report,
compared value by value, with only the disagreements reviewed by Itoro.

Dev reports were labeled before the freeze; test reports only after it,
with the scripts' --test flag (resolve_label_report, check_frozen).

Files in data/labels/ for one report:
  <report_id>.reader_a.json   Reader A (Claude, by eye from the page PNGs)
  <report_id>.reader_b.json   Reader B (LABEL_CHECK_MODEL, scripts/label_reader_b.py)
  <report_id>.review.xlsx     items for Itoro (scripts/compare_labels.py)
  <report_id>.json            final labels (scripts/finalize_labels.py)

This module holds what the three scripts share: the Reader B prompt and
reply parsing, the comparison (`compare`), and the review sheet format.

Matching. Two readings are the same label if they have the same property
and test type and the same pressure (both None, or equal within print
precision). Inside such a group, pairs are formed greedily by the nearest
value, on the same page only. Two paired values agree if they
are equal after rounding to the coarser of their printed precisions
(1.45 and 1.452 agree; 1.45 and 1.46 don't) and their units are the same
text up to case, spaces and dots.

Values left unpaired get a second chance: the same property and number on
the same page, but a different test type or pressure, is one reading with
two conventions (e.g. "density at bubble point" with or without the
bubble-point pressure attached), not two values. Only then are values of
the first kind paired across pages (a value one reader took from another
page that prints it too).

Itoro's labeling conventions (data/labels/CONVENTIONS.md) pre-fill the
answer of every row they settle (pvt_agent.label_conventions); the sheet
names the convention in column resolved_by, and Itoro can overrule it.

Review items (one spreadsheet row each):
  value_disagreement      paired, values differ
  unit_disagreement       paired, values agree, printed units differ
  condition_disagreement  same number and page, different test type or pressure
  only_a / only_b         one reader found a value the other did not
  rule_flag               an agreed value implicated in an R1-R10 error or warning
  label_question          Reader A asks Itoro something the conventions don't
                          cover (a flag "label_question: <text>" on its value)

Label questions (test labeling). Reader A doesn't add conventions while
labeling test reports. A case they don't cover is flagged on the value, and
the question goes to Itoro on the value's row (column "question"), whatever
its kind; a new label_question row is made for an agreed value. No
convention pre-fills a row with a question (without_questions), and a
blank answer stops finalize. The flag is not copied into the final label.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from pvt_agent.paths import LABELS_DIR, PAGES_DIR, PROJECT_ROOT
from pvt_agent.schema import ExtractionRecord, LabelSource, PVTValue, Quantity, TestType
from pvt_agent.splits import SplitViolationError, load_splits
from pvt_agent.validation.rules import Severity, run_checks

# --------------------------------------------------------------------------
# Files and the split rule
# --------------------------------------------------------------------------


FREEZE_TAG = "agent-freeze-v2"
# Documented crash fixes after the freeze (docs/findings.md, "Bug fixes after
# the freeze"), in order: the tag on each fix commit and the frozen files the
# fix may change. Nothing else under FROZEN_PATHS may differ between tags.
CRASH_FIX_TAGS: list[tuple[str, tuple[str, ...]]] = [
    ("agent-freeze-v2-fix1", ("src/pvt_agent/validation/rules.py",)),
]
# What must not change while test reports are labeled: the agent, its
# validation rules and the labeling conventions (CLAUDE.md, the freeze rule).
FROZEN_PATHS = ["src/pvt_agent/agent", "src/pvt_agent/validation",
                "src/pvt_agent/label_conventions.py", "data/labels/CONVENTIONS.md"]


def check_frozen() -> None:
    """Refuse test labeling (and the final evaluation) unless FREEZE_TAG
    exists and FROZEN_PATHS are unchanged since it (committed or not),
    apart from the documented crash fixes.

    Test labels are made only after the system is frozen, so that what
    Reader A sees on the test pages can't flow back into the agent. A crash
    fix in CRASH_FIX_TAGS may change only the files listed with its tag;
    after the last tag nothing may change.
    """
    import subprocess  # only needed here

    def git(*args: str) -> int:
        return subprocess.run(["git", *args], cwd=PROJECT_ROOT, capture_output=True).returncode

    if git("rev-parse", "-q", "--verify", f"refs/tags/{FREEZE_TAG}") != 0:
        raise SplitViolationError(f"tag {FREEZE_TAG} not found: test reports are labeled "
                                  "only after the agent is frozen")
    base = FREEZE_TAG
    for tag, allowed in CRASH_FIX_TAGS:
        if git("rev-parse", "-q", "--verify", f"refs/tags/{tag}") != 0:
            raise SplitViolationError(f"crash-fix tag {tag} not found")
        changed = subprocess.run(["git", "diff", "--name-only", base, tag, "--", *FROZEN_PATHS],
                                 cwd=PROJECT_ROOT, capture_output=True, text=True).stdout.split()
        if set(changed) - set(allowed):
            raise SplitViolationError(f"{tag} changes frozen files beyond its crash fix: "
                                      f"{sorted(set(changed) - set(allowed))}")
        base = tag
    if git("diff", "--quiet", base, "--", *FROZEN_PATHS) != 0:
        raise SplitViolationError(f"{', '.join(FROZEN_PATHS)} changed since {base}; "
                                  "test labeling needs the frozen agent and conventions")


def resolve_label_report(name: str, allow_test: bool = False) -> str:
    """report_id for a report id or wellbore name.

    Test reports are refused unless allow_test is set (the scripts' --test
    flag), and then only after the freeze (check_frozen). Labeling is the
    one development step allowed to read test pages: their labels are the
    ground truth of the final evaluation (docs/findings.md, "Test-set
    labeling").
    """
    splits = load_splits()
    matches = [rid for rid, info in splits.items()
               if name in (rid, info.wellbore, info.file)]
    if not matches:
        raise KeyError(f"{name!r} is not a report id or wellbore in data/splits.json")
    rid = matches[0]
    if splits[rid].split == "test":
        if not allow_test:
            raise SplitViolationError(
                f"{rid} is a test report; label it with --test (after the freeze only)")
        check_frozen()
    elif splits[rid].split != "dev":
        raise SplitViolationError(f"{rid} is a {splits[rid].split} report")
    return rid


def resolve_dev_report(name: str) -> str:
    """report_id for a dev report id or wellbore name; refuses test reports."""
    return resolve_label_report(name, allow_test=False)



def reader_path(report_id: str, reader: str) -> Path:
    """data/labels/<report_id>.reader_<a|b>.json"""
    return LABELS_DIR / f"{report_id}.reader_{reader}.json"


def review_path(report_id: str) -> Path:
    """data/labels/<report_id>.review.xlsx"""
    return LABELS_DIR / f"{report_id}.review.xlsx"


def final_path(report_id: str) -> Path:
    """data/labels/<report_id>.json"""
    return LABELS_DIR / f"{report_id}.json"


def png_relpath(report_id: str, page: int) -> str:
    """Page image path relative to the project root, as shown in the sheet."""
    return str((PAGES_DIR / report_id / f"page_{page}.png").relative_to(PROJECT_ROOT))


def file_sha256(path: Path) -> str:
    """Hash of a reader file, stored in the review sheet so finalize can
    refuse a sheet made from different reader files."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --------------------------------------------------------------------------
# Reader B: prompt and reply parsing
# --------------------------------------------------------------------------

READER_B_PROMPT = """\
You are transcribing one scanned page of a 1968-1984 reservoir fluid (PVT)
laboratory report. Read the page image and transcribe every printed value
of the properties below into JSON. Copy numbers and units exactly as
printed; do not convert units, round, or compute anything.

Properties (use these exact names):
  reservoir_temperature, reservoir_pressure, bubble_point_pressure,
  solution_gor (Rs, gas-oil ratio), oil_fvf (Bo, formation volume factor,
  relative oil volume), oil_viscosity, oil_density,
  stock_tank_api_or_density (stock-tank or residual oil gravity in °API or
  its density), gas_gravity, gas_fvf (Bg), gas_z_factor (Z),
  relative_volume (CCE V/Vsat or V/Vb), oil_compressibility.

test_type: one of CCE, DL, SEPARATOR, FLASH, DST, CORRECTED_TO_SEPARATOR, UNKNOWN.
  "pressure-volume relations" / "constant mass expansion" = CCE;
  "differential vaporisation / liberation / depletion" = DL;
  a single-stage flash to stock tank = FLASH; multi-stage separator tests =
  SEPARATOR; DL data adjusted to separator conditions = CORRECTED_TO_SEPARATOR;
  field or bottom-hole (DST, sampling) data = DST; anything else
  (summary lines with no test named, ambient-temperature saturation
  pressures, viscosity tables measured separately) = UNKNOWN.

Rules:
- One table row gives one value per property column. The row's pressure
  goes in "pressure" (value and unit as printed in the column header),
  not as a value of its own. Rows of CCE, DL and corrected tables always
  need a pressure.
- unit_as_printed: the unit printed in the column header or next to the
  number. If the unit is only defined in a footnote, or not printed, use
  null and copy the footnote text into "basis".
- basis: free text needed to interpret the number, e.g. "per barrel of
  residual oil at 60°F", "per stock-tank barrel", "at bubble point",
  "average from 5000 to 4000 psi", "separator gas" vs "stock-tank gas".
- Bubble point: label it where it is stated or determined (summary lines,
  the CCE saturation-pressure row, ambient saturation checks). Do not
  label a "Pb" marker that only labels a row of a viscosity or DL table.
- Separator tests: each stage's gas-oil ratio, with that stage's pressure
  and temperature; stock-tank gravity and the test's Bo (Bofb) with the
  first-stage pressure; gas gravity per stage, with the stage's pressure.
- Compressibility over an interval: the interval in "basis", its upper
  pressure in "pressure".
- Do not transcribe: compositions (mol %), molecular weights, Y-function,
  relative total volume, gas viscosity, specific volume, thermal expansion,
  pump readings, sample volumes, or prose that only repeats a number from a
  table.
- flags (a list, may be empty): "inequality_lt" / "inequality_gt" for
  "less than" / "greater than"; "handwritten" for a handwritten value or
  correction (give the corrected value); "calculated" if the page says the
  values are calculated or simulated; "illegible" if you cannot read a
  printed number (then value is null and basis says why).
- table_label: the table title as printed. raw_snippet: the printed text
  of the row or line the value comes from.

Reply with JSON only, in this shape:
{"values": [
  {"property": "...", "value": 1.234, "unit_as_printed": "..." or null,
   "test_type": "...", "pressure": {"value": 0, "unit": "..."} or null,
   "temperature": {"value": 0, "unit": "..."} or null,
   "basis": "..." or null, "sample_id": "..." or null,
   "table_label": "...", "raw_snippet": "...", "flags": []}
]}
If the page has none of these values, reply {"values": []}.
"""


@dataclass
class Reject:
    """A value from the model that failed schema validation."""

    page: int
    item: Any
    error: str


def parse_reader_b_reply(text: str, report_id: str, page: int) -> tuple[list[PVTValue], list[Reject]]:
    """Turn a Reader B reply for one page into PVTValues.

    Provenance file/page/method are set here, not by the model, so they
    can't be wrong. Items that fail the schema are returned as Rejects
    rather than dropped silently.
    """
    data = _json_from_reply(text)
    items = data.get("values", []) if isinstance(data, dict) else data
    values, rejects = [], []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            rejects.append(Reject(page, item, "not an object"))
            continue
        item = dict(item)
        prov = {"file": f"{report_id}.pdf", "page": page,
                "table_label": item.pop("table_label", None),
                "raw_snippet": str(item.pop("raw_snippet", "") or "(none)"),
                "extraction_method": "vision"}
        item.pop("page", None)
        try:
            values.append(PVTValue.model_validate({**item, "provenance": prov}))
        except ValidationError as exc:
            rejects.append(Reject(page, item, "; ".join(
                f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())))
    return values, rejects


def _json_from_reply(text: str) -> Any:
    """Parse JSON from a reply that may wrap it in ```json fences."""
    text = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start:end + 1])
        raise


# --------------------------------------------------------------------------
# Comparison
# --------------------------------------------------------------------------

KINDS = ("value_disagreement", "unit_disagreement", "condition_disagreement",
         "only_a", "only_b", "label_question", "rule_flag")
QUESTION_FLAG = "label_question:"


def questions_of(v: PVTValue) -> list[str]:
    """Reader A's label questions on a value (flags "label_question: <text>")."""
    return [f[len(QUESTION_FLAG):].strip() for f in v.flags if f.startswith(QUESTION_FLAG)]


def _decimals(x: float) -> int:
    """Decimal places of a number as stored, e.g. 1.45 -> 2, 168.4 -> 1, 7 -> 0.

    Labels store numbers as printed, so this is the printed precision
    (except trailing zeros, which JSON drops: 1.000 -> 0, a loose but safe
    tolerance).
    """
    exp = Decimal(repr(float(x))).normalize().as_tuple().exponent
    return max(0, -int(exp))


def values_agree(a: float | None, b: float | None) -> bool:
    """Equal after rounding to the coarser printed precision of the two."""
    if a is None or b is None:
        return a is None and b is None
    d = min(_decimals(a), _decimals(b))
    tol = 0.5 * 10 ** (-d) + 1e-12 * max(abs(a), abs(b))
    return abs(a - b) <= tol


def normalize_unit_text(unit: str | None) -> str:
    """Unit text compared between readers: case, spaces and dots ignored."""
    return re.sub(r"[\s.]", "", (unit or "").lower())


def _pressure_key(v: PVTValue) -> float | None:
    return None if v.pressure is None else float(v.pressure.value)


def _same_pressure(a: PVTValue, b: PVTValue) -> bool:
    pa, pb = _pressure_key(a), _pressure_key(b)
    if pa is None or pb is None:
        return pa is None and pb is None
    return values_agree(pa, pb)


@dataclass
class Item:
    """One row of the review sheet."""

    item_id: int
    kind: str
    a: int | None  # index into Reader A's values
    b: int | None  # index into Reader B's values
    rules: list[str] = field(default_factory=list)  # "R1 warn: message"
    questions: list[str] = field(default_factory=list)  # Reader A's label questions


@dataclass
class Comparison:
    """Result of comparing Reader A and Reader B for one report."""

    report_id: str
    a: ExtractionRecord
    b: ExtractionRecord
    pairs: list[tuple[int, int]]  # all matched (a, b) index pairs
    items: list[Item]

    @property
    def agreed(self) -> list[tuple[int, int]]:
        """Pairs that agree in value and unit (rule flags may still apply)."""
        flagged = {(i.a, i.b) for i in self.items
                   if i.kind in ("value_disagreement", "unit_disagreement")}
        return [p for p in self.pairs if p not in flagged]

    def counts(self) -> dict[str, int]:
        """Number of items of each kind, plus agreed pairs."""
        out = {k: sum(i.kind == k for i in self.items) for k in KINDS}
        out["agreed_pairs"] = len(self.agreed)
        return out


def compare(a: ExtractionRecord, b: ExtractionRecord) -> Comparison:
    """Match Reader A and Reader B values and list what needs review.

    Deterministic for the same inputs, so finalize_labels.py can rebuild
    the same items and read the answers by item_id.
    """
    if a.report_id != b.report_id:
        raise ValueError(f"different reports: {a.report_id} vs {b.report_id}")

    # Candidate pairs: same property, test type and pressure, ranked by the
    # relative value gap.
    cands = []
    for i, va in enumerate(a.values):
        for j, vb in enumerate(b.values):
            if va.property != vb.property or va.test_type != vb.test_type:
                continue
            if not _same_pressure(va, vb):
                continue
            same_page = va.provenance.page == vb.provenance.page
            if va.value is None or vb.value is None:
                gap = 0.0 if va.value is vb.value else 0.5
            else:
                gap = abs(va.value - vb.value) / max(abs(va.value), abs(vb.value), 1e-12)
            cands.append((not same_page, gap, i, j))
    cands.sort()
    used_a: set[int] = set()
    used_b: set[int] = set()
    pairs: list[tuple[int, int]] = []
    items: list[Item] = []

    def pair_up(cross_page: bool) -> None:
        """Greedy pairing of same-page (or, after that, cross-page) candidates."""
        for other_page, _, i, j in cands:
            if other_page == cross_page and i not in used_a and j not in used_b:
                used_a.add(i)
                used_b.add(j)
                pairs.append((i, j))
                va, vb = a.values[i], b.values[j]
                if not values_agree(va.value, vb.value):
                    items.append(Item(0, "value_disagreement", i, j))
                elif normalize_unit_text(va.unit_as_printed) != normalize_unit_text(vb.unit_as_printed):
                    items.append(Item(0, "unit_disagreement", i, j))

    # Order matters: a same-page match, even one with different conditions,
    # beats a match across pages. (6407/9-1: A's p.4 reservoir temperature
    # once paired with a 149 °F that B took from p.7, leaving B's own p.4
    # reading unmatched.)
    pair_up(cross_page=False)

    # Same property, page and number, but the readers attached different
    # conditions (test type, pressure, temperature).
    for i, va in enumerate(a.values):
        if i in used_a:
            continue
        for j, vb in enumerate(b.values):
            if (j not in used_b and va.property == vb.property
                    and va.provenance.page == vb.provenance.page
                    and va.value is not None and values_agree(va.value, vb.value)):
                used_a.add(i)
                used_b.add(j)
                items.append(Item(0, "condition_disagreement", i, j))
                break

    # Last, the same value attributed to different pages.
    pair_up(cross_page=True)
    pairs.sort()
    items += [Item(0, "only_a", i, None) for i in range(len(a.values)) if i not in used_a]
    items += [Item(0, "only_b", None, j) for j in range(len(b.values)) if j not in used_b]

    # Rules run on Reader A's reading of everything (B's for only_b), so a
    # value either reader got wrong can still trip a rule. Findings on a
    # value that already has a row are added to that row; findings on an
    # agreed value become rule_flag rows.
    candidate, origin = _candidate_record(a, b, items)
    by_value: dict[tuple[str, int], Item] = {}
    for it in items:
        if it.a is not None:
            by_value[("a", it.a)] = it
        if it.b is not None:
            by_value[("b", it.b)] = it
    pair_of_a = dict(pairs)
    for r in run_checks(candidate).results:
        if r.severity == Severity.INFO:
            continue
        text = f"{r.rule_id} {r.severity.value}: {r.message}"
        for k in r.values:
            src = origin[k]
            it = by_value.get(src)
            if it is None:  # an agreed value
                i = src[1]
                it = Item(0, "rule_flag", i, pair_of_a.get(i))
                items.append(it)
                by_value[src] = it
            if text not in it.rules:
                it.rules.append(text)

    # Reader A's label questions: on the value's row, or a row of their own.
    for i, va in enumerate(a.values):
        qs = questions_of(va)
        if not qs:
            continue
        it = by_value.get(("a", i))
        if it is None:
            it = Item(0, "label_question", i, pair_of_a.get(i))
            items.append(it)
            by_value[("a", i)] = it
        it.questions += qs

    order = {k: n for n, k in enumerate(KINDS)}
    items.sort(key=lambda it: (order[it.kind], _page_of(a, b, it), it.a or -1, it.b or -1))
    for n, it in enumerate(items, 1):
        it.item_id = n
    return Comparison(a.report_id, a, b, pairs, items)


def _candidate_record(a: ExtractionRecord, b: ExtractionRecord,
                      items: list[Item]) -> tuple[ExtractionRecord, list[tuple[str, int]]]:
    """All of Reader A's values plus Reader B's unmatched ones, and where
    each came from (("a", i) or ("b", j))."""
    only_b = [it.b for it in items if it.kind == "only_b"]
    values = list(a.values) + [b.values[j] for j in only_b]
    origin = [("a", i) for i in range(len(a.values))] + [("b", j) for j in only_b]
    return a.model_copy(update={"values": values}), origin


def _page_of(a: ExtractionRecord, b: ExtractionRecord, it: Item) -> int:
    v = a.values[it.a] if it.a is not None else b.values[it.b]
    return v.provenance.page


# --------------------------------------------------------------------------
# Review sheet
# --------------------------------------------------------------------------

COLUMNS = [
    ("item_id", 8), ("kind", 18), ("page", 6), ("property", 22), ("test_type", 12),
    ("pressure", 14), ("reader_a", 12), ("unit_a", 14), ("reader_b", 12), ("unit_b", 14),
    ("conditions_a", 26), ("conditions_b", 26),
    ("page_a", 7), ("page_b", 7), ("png", 48), ("table", 30), ("basis_a", 40), ("basis_b", 40),
    ("raw_a", 30), ("raw_b", 30), ("rule_findings", 60), ("question", 50),
    ("correct_value", 18), ("resolved_by", 34), ("note", 40),
]
ANSWER_COL = "correct_value"
RESOLVED_COL = "resolved_by"

HOW_TO = """\
How to answer (column correct_value; add anything else in note):
  value_disagreement      the correct number as printed (required), or "drop".
  unit_disagreement       "a" or "b" (whose unit is right), the correct unit text, or "drop".
  condition_disagreement  "a" or "b" (whose test type / pressure / temperature is right), or "drop".
  only_a / only_b         "keep" (the reader's value is right), a corrected number, or "drop".
  condition or only rows  "merge p.N": the value is the one already labeled on page N;
                          drop it and add its page to that value's also_on_pages.
  rule_flag               leave blank to keep the agreed value; a corrected number to change it;
                          "drop" to remove it. Most rule flags are rule limits, not label errors.
  question column         Reader A's question about a case the conventions don't cover:
                          "keep", a corrected number, or "drop" (plus field changes); a row
                          with a question must be answered, even a rule_flag row.
Any answer can end with field changes, separated by ";":
  unit=<text>   pressure=<number> <unit>   temperature=<number> <unit>   basis=<text>
  basis+=<text> (appended to the basis)   test_type=<DST, CCE, ...>
  ("none" clears a field), e.g.  b; temperature=60 °F   or   a; unit=m3/Sm3 STO
Blank rows of the first four kinds stop finalize_labels.py until answered.
Rows pre-filled by one of Itoro's conventions (data/labels/CONVENTIONS.md) are in the sheet
settled_by_convention (green), named in resolved_by. To overrule one, change correct_value
there and clear resolved_by.
Open the PNG path (relative to the project folder) to see the page.
"""


def _fmt_pressure(v: PVTValue | None) -> str:
    if v is None or v.pressure is None:
        return ""
    return f"{v.pressure.value:g} {v.pressure.unit}"


def _fmt_conditions(v: PVTValue | None) -> str:
    if v is None:
        return ""
    t = f", {v.temperature.value:g} {v.temperature.unit}" if v.temperature else ""
    return f"{v.test_type.value}, {_fmt_pressure(v) or 'no pressure'}{t}"


def item_row(c: Comparison, it: Item) -> dict[str, Any]:
    """The spreadsheet row for one review item."""
    va = c.a.values[it.a] if it.a is not None else None
    vb = c.b.values[it.b] if it.b is not None else None
    v = va or vb
    page = v.provenance.page
    return {
        "item_id": it.item_id, "kind": it.kind, "page": page,
        "property": v.property.value, "test_type": v.test_type.value,
        "pressure": _fmt_pressure(va) or _fmt_pressure(vb),
        "reader_a": va.value if va else None, "unit_a": va.unit_as_printed if va else None,
        "reader_b": vb.value if vb else None, "unit_b": vb.unit_as_printed if vb else None,
        "conditions_a": _fmt_conditions(va), "conditions_b": _fmt_conditions(vb),
        "page_a": va.provenance.page if va else None, "page_b": vb.provenance.page if vb else None,
        "png": png_relpath(c.report_id, page),
        "table": v.provenance.table_label,
        "basis_a": va.basis if va else None, "basis_b": vb.basis if vb else None,
        "raw_a": va.provenance.raw_snippet if va else None,
        "raw_b": vb.provenance.raw_snippet if vb else None,
        "rule_findings": "\n".join(it.rules), "question": "\n".join(it.questions),
        ANSWER_COL: None, RESOLVED_COL: None, "note": None,
    }


def without_questions(c: Comparison, prefills: dict[int, Prefill]) -> dict[int, Prefill]:
    """Pre-fills minus the rows that carry a label question: those are for Itoro."""
    asked = {it.item_id for it in c.items if it.questions}
    return {n: p for n, p in prefills.items() if n not in asked}


@dataclass(frozen=True)
class Prefill:
    """A pre-filled answer for one review row (see pvt_agent.label_conventions)."""

    answer: str
    resolved_by: str  # e.g. "resolved by convention: units_as_printed"
    note: str | None = None


SETTLED_SHEET = "settled_by_convention"


def write_review(c: Comparison, path: Path, reader_files: dict[str, Path],
                 prefills: dict[int, Prefill] | None = None) -> None:
    """Write the review workbook.

    Sheets:
      review                  the rows that still need Itoro (answer cell yellow)
      settled_by_convention   the rows one of Itoro's conventions pre-filled
                              (green); Itoro can overrule any of them there
      meta                    reader file hashes, counts, how to answer
    Both answer sheets have the same columns and the PNG path as a link;
    read_review reads them together. (Dev sheets, written before this
    split, have every row in "review".)
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    prefills = prefills or {}
    names = [name for name, _ in COLUMNS]
    answer_n, resolved_n, png_n = (names.index(n) + 1 for n in (ANSWER_COL, RESOLVED_COL, "png"))
    yellow = PatternFill("solid", fgColor="FFF2CC")
    green = PatternFill("solid", fgColor="E2EFDA")

    def sheet(ws) -> None:
        ws.append(names)
        for n, (_, width) in enumerate(COLUMNS, 1):
            ws.cell(1, n).font = Font(bold=True)
            ws.column_dimensions[ws.cell(1, n).column_letter].width = width
        ws.freeze_panes = "B2"

    def add(ws, it: Item) -> None:
        row = item_row(c, it)
        pre = prefills.get(it.item_id)
        if pre is not None:
            row.update({ANSWER_COL: pre.answer, RESOLVED_COL: pre.resolved_by, "note": pre.note})
        ws.append([row[name] for name in names])
        r = ws.max_row
        link = ws.cell(r, png_n)
        link.hyperlink = str(PROJECT_ROOT / row["png"])
        link.font = Font(color="0563C1", underline="single")
        ws.cell(r, answer_n).fill = green if pre is not None else yellow
        if pre is not None:
            ws.cell(r, resolved_n).fill = green
        for n in range(1, len(COLUMNS) + 1):
            ws.cell(r, n).alignment = Alignment(vertical="top", wrap_text=True)

    wb = Workbook()
    ws = wb.active
    ws.title = "review"
    settled = wb.create_sheet(SETTLED_SHEET)
    for s in (ws, settled):
        sheet(s)
    for it in c.items:
        add(settled if it.item_id in prefills else ws, it)
    for s in (ws, settled):
        if s.max_row > 1:
            s.auto_filter.ref = s.dimensions

    meta = wb.create_sheet("meta")
    meta.append(["report_id", c.report_id])
    for reader, p in reader_files.items():
        meta.append([f"{reader}_sha256", file_sha256(p)])
    for k, n in c.counts().items():
        meta.append([k, n])
    meta.append([])
    for line in HOW_TO.splitlines():
        meta.append([line])
    meta.column_dimensions["A"].width = 100
    wb.save(path)


def read_review(path: Path) -> tuple[dict[int, dict[str, Any]], dict[str, str]]:
    """Answers by item_id ({"correct_value", "resolved_by", "note", "kind"})
    from sheets "review" and "settled_by_convention", and the meta sheet."""
    from openpyxl import load_workbook

    wb = load_workbook(path, data_only=True)
    answers = {}
    for ws in [wb[n] for n in ("review", SETTLED_SHEET) if n in wb.sheetnames]:
        header = [c.value for c in ws[1]]
        for row in ws.iter_rows(min_row=2, values_only=True):
            rec = dict(zip(header, row))
            if rec.get("item_id") is None:
                continue
            answers[int(rec["item_id"])] = {ANSWER_COL: rec.get(ANSWER_COL),
                                            RESOLVED_COL: rec.get(RESOLVED_COL),
                                            "note": rec.get("note"), "kind": rec.get("kind")}
    meta = {str(r[0]): str(r[1]) for r in wb["meta"].iter_rows(values_only=True)
            if r and r[0] and len(r) > 1 and r[1] is not None}
    return answers, meta


# --------------------------------------------------------------------------
# Finalize
# --------------------------------------------------------------------------


class UnresolvedError(ValueError):
    """Review items that still need an answer."""


@dataclass(frozen=True)
class Answer:
    """One parsed correct_value cell.

    base: None (blank), "keep", "drop", "a", "b", a number, or unit text
          (unit rows); "merge" with merge_page set.
    changes: field -> text from "; field=value" parts (unit, pressure,
          temperature, basis); "" means clear the field.
    """

    base: str | float | None
    changes: dict[str, str] = field(default_factory=dict)
    merge_page: int | None = None


# "basis+=" appends to the basis (with "; "), so a note can be added to a basis
# that itself contains ";", which separates the parts of an answer.
_CHANGE = re.compile(r"^\s*(unit|pressure|temperature|basis\+|basis|test_type)\s*=\s*(.*?)\s*$",
                     re.I)
_MERGE = re.compile(r"^merge\s+(?:into\s+)?p(?:age)?\.?\s*(\d+)$", re.I)


def parse_answer(raw: Any) -> Answer:
    """Parse a correct_value cell (see HOW_TO). Raises ValueError if a
    field change is malformed."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return Answer(None)
    if isinstance(raw, (int, float)):
        return Answer(float(raw))
    parts = [p for p in str(raw).split(";")]
    # "air=1" is a unit, not a field change: only known field names count.
    base_text = "" if _CHANGE.match(parts[0]) else parts.pop(0).strip()
    changes = {}
    for part in parts:
        if not part.strip():
            continue
        m = _CHANGE.match(part)
        if not m:
            raise ValueError(f"can't read {part.strip()!r}; use field=value with unit, "
                             "pressure, temperature, basis, basis+ or test_type")
        text = m.group(2)
        changes[m.group(1).lower()] = "" if text.lower() in ("none", "null") else text
    if not base_text:
        return Answer(None, changes)
    if m := _MERGE.match(base_text):
        return Answer("merge", changes, int(m.group(1)))
    if base_text.lower() in ("keep", "drop", "a", "b"):
        return Answer(base_text.lower(), changes)
    try:
        return Answer(float(base_text.replace(",", "")), changes)
    except ValueError:
        return Answer(base_text, changes)  # unit text, for unit_disagreement rows


def _quantity(text: str) -> Quantity:
    """ "60 °F" -> Quantity(60, "°F")."""
    m = re.match(r"^\s*(-?[\d.,]+)\s*(\S.*?)\s*$", text)
    if not m:
        raise ValueError(f"expected '<number> <unit>', got {text!r}")
    return Quantity(value=float(m.group(1).replace(",", "")), unit=m.group(2))


def apply_changes(v: PVTValue, changes: dict[str, str]) -> PVTValue:
    """Apply "; field=value" changes from an answer to a value."""
    update: dict[str, Any] = {}
    for name, text in changes.items():
        if name == "unit":
            update["unit_as_printed"] = text or None
        elif name == "basis":
            update["basis"] = text or None
        elif name == "basis+":
            update["basis"] = f"{v.basis}; {text}" if v.basis else text
        elif name == "test_type":
            update["test_type"] = TestType(text.upper())
        else:
            update[name] = _quantity(text) if text else None
    return v.model_copy(update=update)


def finalize(c: Comparison, answers: dict[int, dict[str, Any]], created_by: str) -> ExtractionRecord:
    """Merge agreed values and Itoro's answers into the final record.

    Agreed values take Reader A's fields, with the more precisely printed
    of the two numbers, and label_source=double_read_agreed. Any value
    whose row has an answer gets label_source=adjudicated_by_itoro: the
    answer is Itoro's, typed or pre-filled by one of Itoro's conventions.
    Field changes in an answer ("; unit=...") are applied last; "merge p.N"
    adds the row's page to also_on_pages of the value labeled on page N.

    Raises UnresolvedError listing item_ids that need an answer.
    """
    by_a = {it.a: it for it in c.items if it.a is not None}
    unresolved: list[int] = []
    bad: list[tuple[int, str]] = []
    out: list[PVTValue] = []
    merges: list[tuple[Item, PVTValue, int]] = []

    def answer_for(it: Item) -> Answer | None:
        try:
            return parse_answer(answers.get(it.item_id, {}).get(ANSWER_COL))
        except ValueError as exc:
            bad.append((it.item_id, str(exc)))
            return None

    def emit(v: PVTValue, source: LabelSource, ans: Answer | None, it: Item | None = None,
             **update: Any) -> None:
        v = v.model_copy(update={"label_source": source, **update})
        v = v.model_copy(update={"flags": [f for f in v.flags if not f.startswith(QUESTION_FLAG)]})
        if ans is not None and ans.changes:
            try:
                v = apply_changes(v, ans.changes)
            except ValueError as exc:
                bad.append((it.item_id if it else -1, str(exc)))
                return
            v = v.model_copy(update={"label_source": LabelSource.ADJUDICATED_BY_ITORO})
        out.append(v)

    # 1. Matched pairs (agreed, or with a review row).
    for i, j in c.pairs:
        va, vb = c.a.values[i], c.b.values[j]
        it = by_a.get(i)
        agreed_value = va.value
        if va.value is not None and vb.value is not None and _decimals(vb.value) > _decimals(va.value):
            agreed_value = vb.value
        if it is None:
            emit(va, LabelSource.DOUBLE_READ_AGREED, None, value=agreed_value)
            continue
        ans = answer_for(it)
        if ans is None:
            continue
        a = ans.base
        if it.kind == "rule_flag" and a in (None, "keep") and not it.questions:
            emit(va, LabelSource.DOUBLE_READ_AGREED, ans, it, value=agreed_value)
        elif a == "keep" and it.kind in ("rule_flag", "label_question"):
            emit(va, LabelSource.ADJUDICATED_BY_ITORO, ans, it, value=agreed_value)
        elif a == "drop":
            continue
        elif a is None and not ans.changes:
            unresolved.append(it.item_id)
        elif it.kind == "unit_disagreement" and not isinstance(a, float):
            if a in ("a", "b"):
                unit = (va if a == "a" else vb).unit_as_printed
            elif a is None:
                unit = va.unit_as_printed
            else:
                unit = None if str(a).lower() in ("none", "null") else str(a)
            emit(va, LabelSource.ADJUDICATED_BY_ITORO, ans, it, value=agreed_value,
                 unit_as_printed=unit)
        elif isinstance(a, float):
            emit(va, LabelSource.ADJUDICATED_BY_ITORO, ans, it, value=a,
                 flags=[f for f in va.flags if f != "illegible"])
        elif a == "keep" and it.kind == "value_disagreement":
            bad.append((it.item_id, "say which number is right, not 'keep'"))
        else:
            bad.append((it.item_id, f"can't use answer {a!r}"))

    # 2. Same number, different conditions: the chosen reader's value as a whole.
    for it in c.items:
        if it.kind != "condition_disagreement":
            continue
        ans = answer_for(it)
        if ans is None:
            continue
        if ans.base is None:
            unresolved.append(it.item_id)
        elif ans.base in ("a", "b"):
            emit(c.a.values[it.a] if ans.base == "a" else c.b.values[it.b],
                 LabelSource.ADJUDICATED_BY_ITORO, ans, it)
        elif ans.base == "merge":
            merges.append((it, c.a.values[it.a], ans.merge_page))
        elif ans.base != "drop":
            bad.append((it.item_id, f"answer 'a', 'b', 'merge p.N' or 'drop', not {ans.base!r}"))

    # 3. Values only one reader found.
    for it in c.items:
        if it.kind not in ("only_a", "only_b"):
            continue
        v = c.a.values[it.a] if it.kind == "only_a" else c.b.values[it.b]
        ans = answer_for(it)
        if ans is None:
            continue
        if ans.base is None:
            unresolved.append(it.item_id)
        elif ans.base == "keep":
            emit(v, LabelSource.ADJUDICATED_BY_ITORO, ans, it)
        elif ans.base == "merge":
            merges.append((it, v, ans.merge_page))
        elif isinstance(ans.base, float):
            emit(v, LabelSource.ADJUDICATED_BY_ITORO, ans, it, value=ans.base,
                 flags=[f for f in v.flags if f != "illegible"])
        elif ans.base != "drop":
            bad.append((it.item_id, f"can't use answer {ans.base!r}"))

    # 4. "merge p.N": the value is already labeled on page N.
    for it, v, page in merges:
        targets = [n for n, t in enumerate(out) if t.property == v.property
                   and t.provenance.page == page and values_agree(t.value, v.value)]
        if len(targets) != 1:
            bad.append((it.item_id, f"merge p.{page}: {len(targets)} labeled {v.property.value} "
                                    f"values of {v.value:g} on page {page}, need exactly 1"))
            continue
        t = out[targets[0]]
        pages = sorted(set(t.provenance.also_on_pages) | {v.provenance.page})
        out[targets[0]] = t.model_copy(update={
            "provenance": t.provenance.model_copy(update={"also_on_pages": pages})})

    if unresolved or bad:
        msg = []
        if unresolved:
            msg.append(f"{len(unresolved)} items need an answer: {sorted(unresolved)}")
        msg += [f"item {n}: {why}" for n, why in bad]
        raise UnresolvedError("; ".join(msg))

    # Stable sort: report order within a page is kept.
    return c.a.model_copy(update={
        "created_by": created_by, "created_at": datetime.now(timezone.utc),
        "values": sorted(out, key=lambda v: v.provenance.page),
        "notes": (c.a.notes or "") + " Final labels: double read (Reader A + Reader B), "
                 "disagreements adjudicated by Itoro (typed, or by Itoro's conventions in "
                 "data/labels/CONVENTIONS.md); see label_source and the review sheet."})
