"""
Double-read labeling: two independent transcriptions of each dev report,
compared value by value, with only the disagreements reviewed by Itoro.

Files in data/labels/ for one report:
  <report_id>.reader_a.json   Reader A (Claude, by eye from the page PNGs)
  <report_id>.reader_b.json   Reader B (LABEL_CHECK_MODEL, scripts/label_reader_b.py)
  <report_id>.review.xlsx     items for Itoro (scripts/compare_labels.py)
  <report_id>.json            final labels (scripts/finalize_labels.py)

This module holds what the three scripts share: the Reader B prompt and
reply parsing, the comparison (`compare`), and the review sheet format.

Matching. Two readings are the same label if they have the same property
and test type and the same pressure (both None, or equal within print
precision). Inside such a group, pairs are formed greedily by closeness:
same page first, then the nearest value. Two paired values agree if they
are equal after rounding to the coarser of their printed precisions
(1.45 and 1.452 agree; 1.45 and 1.46 don't) and their units are the same
text up to case, spaces and dots.

Values left unpaired get a second chance: the same property and number on
the same page, but a different test type or pressure, is one reading with
two conventions (e.g. "density at bubble point" with or without the
bubble-point pressure attached), not two values.

Review items (one spreadsheet row each):
  value_disagreement      paired, values differ
  unit_disagreement       paired, values agree, printed units differ
  condition_disagreement  same number and page, different test type or pressure
  only_a / only_b         one reader found a value the other did not
  rule_flag               an agreed value implicated in an R1-R10 error or warning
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
from pvt_agent.schema import ExtractionRecord, LabelSource, PVTValue
from pvt_agent.splits import SplitViolationError, load_splits
from pvt_agent.validation.rules import Severity, run_checks

# --------------------------------------------------------------------------
# Files and the dev-only rule
# --------------------------------------------------------------------------


def resolve_dev_report(name: str) -> str:
    """report_id for a report id or wellbore name; refuses test reports.

    Labels for test reports are made only after the system is frozen, so
    this pipeline accepts dev reports only.
    """
    splits = load_splits()
    matches = [rid for rid, info in splits.items()
               if name in (rid, info.wellbore, info.file)]
    if not matches:
        raise KeyError(f"{name!r} is not a report id or wellbore in data/splits.json")
    rid = matches[0]
    if splits[rid].split != "dev":
        raise SplitViolationError(
            f"{rid} is a {splits[rid].split} report; the labeling pipeline is for dev "
            "reports only (test reports are labeled after the system is frozen)")
    return rid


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
         "only_a", "only_b", "rule_flag")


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

    # Candidate pairs: same property, test type and pressure. Cost: a page
    # mismatch outweighs any value difference, then the relative value gap.
    cands = []
    for i, va in enumerate(a.values):
        for j, vb in enumerate(b.values):
            if va.property != vb.property or va.test_type != vb.test_type:
                continue
            if not _same_pressure(va, vb):
                continue
            page_cost = 0 if va.provenance.page == vb.provenance.page else 1
            if va.value is None or vb.value is None:
                gap = 0.0 if va.value is vb.value else 0.5
            else:
                gap = abs(va.value - vb.value) / max(abs(va.value), abs(vb.value), 1e-12)
            cands.append((page_cost, gap, i, j))
    cands.sort()
    used_a, used_b, pairs = set(), set(), []
    for _, _, i, j in cands:
        if i not in used_a and j not in used_b:
            used_a.add(i)
            used_b.add(j)
            pairs.append((i, j))
    pairs.sort()

    items: list[Item] = []
    for i, j in pairs:
        va, vb = a.values[i], b.values[j]
        if not values_agree(va.value, vb.value):
            items.append(Item(0, "value_disagreement", i, j))
        elif normalize_unit_text(va.unit_as_printed) != normalize_unit_text(vb.unit_as_printed):
            items.append(Item(0, "unit_disagreement", i, j))

    # Second pass over the leftovers: same property, page and number, but
    # the readers attached different conditions.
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
    ("page_a", 7), ("page_b", 7), ("png", 48), ("table", 30), ("basis_a", 40),
    ("raw_a", 30), ("raw_b", 30), ("rule_findings", 60),
    ("correct_value", 14), ("note", 30),
]
ANSWER_COL = "correct_value"

HOW_TO = """\
How to answer (column correct_value; add anything else in note):
  value_disagreement      the correct number as printed (required), or "drop".
  unit_disagreement       "a" or "b" (whose unit is right), the correct unit text, or "drop".
  condition_disagreement  "a" or "b" (whose test type / pressure / temperature is right), or "drop".
  only_a / only_b         "keep" (the reader's value is right), a corrected number, or "drop".
  rule_flag           leave blank to keep the agreed value; a corrected number to change it;
                      "drop" to remove it. Most rule flags are rule limits, not label errors.
Blank rows of the first four kinds stop finalize_labels.py until answered.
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
        "table": v.provenance.table_label, "basis_a": (va or vb).basis,
        "raw_a": va.provenance.raw_snippet if va else None,
        "raw_b": vb.provenance.raw_snippet if vb else None,
        "rule_findings": "\n".join(it.rules), ANSWER_COL: None, "note": None,
    }


def write_review(c: Comparison, path: Path, reader_files: dict[str, Path]) -> None:
    """Write the review workbook: sheet "review" (one row per item, PNG
    paths as links) and sheet "meta" (reader file hashes, counts, how to answer)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "review"
    ws.append([name for name, _ in COLUMNS])
    for n, (_, width) in enumerate(COLUMNS, 1):
        ws.cell(1, n).font = Font(bold=True)
        ws.column_dimensions[ws.cell(1, n).column_letter].width = width
    answer_n = [name for name, _ in COLUMNS].index(ANSWER_COL) + 1
    png_n = [name for name, _ in COLUMNS].index("png") + 1
    yellow = PatternFill("solid", fgColor="FFF2CC")
    for it in c.items:
        row = item_row(c, it)
        ws.append([row[name] for name, _ in COLUMNS])
        r = ws.max_row
        link = ws.cell(r, png_n)
        link.hyperlink = str(PROJECT_ROOT / row["png"])
        link.font = Font(color="0563C1", underline="single")
        ws.cell(r, answer_n).fill = yellow
        for n in range(1, len(COLUMNS) + 1):
            ws.cell(r, n).alignment = Alignment(vertical="top", wrap_text=True)
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = ws.dimensions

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
    """Answers by item_id ({"correct_value", "note", "kind"}) and the meta sheet."""
    from openpyxl import load_workbook

    wb = load_workbook(path, data_only=True)
    ws = wb["review"]
    header = [c.value for c in ws[1]]
    answers = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        rec = dict(zip(header, row))
        if rec.get("item_id") is None:
            continue
        answers[int(rec["item_id"])] = {"correct_value": rec.get(ANSWER_COL),
                                        "note": rec.get("note"), "kind": rec.get("kind")}
    meta = {str(r[0]): str(r[1]) for r in wb["meta"].iter_rows(values_only=True)
            if r and r[0] and len(r) > 1 and r[1] is not None}
    return answers, meta


# --------------------------------------------------------------------------
# Finalize
# --------------------------------------------------------------------------


class UnresolvedError(ValueError):
    """Review items that still need an answer."""


def _parse_answer(raw: Any) -> str | float | None:
    """None (blank), "keep", "drop", "a", "b", or a number (commas allowed)."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    s = str(raw).strip()
    if s.lower() in ("keep", "drop", "a", "b"):
        return s.lower()
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return s  # unit text, for unit_disagreement rows


def finalize(c: Comparison, answers: dict[int, dict[str, Any]], created_by: str) -> ExtractionRecord:
    """Merge agreed values and Itoro's answers into the final record.

    Agreed values take Reader A's fields, with the more precisely printed
    of the two numbers, and label_source=double_read_agreed. Any value
    Itoro answered gets label_source=adjudicated_by_itoro.

    Raises UnresolvedError listing item_ids that need an answer.
    """
    by_a = {it.a: it for it in c.items if it.a is not None}
    unresolved, bad, out = [], [], []

    def tag(v: PVTValue, source: LabelSource, **update: Any) -> PVTValue:
        return v.model_copy(update={"label_source": source, **update})

    # 1. Matched pairs (agreed, or with a review row).
    for i, j in c.pairs:
        va, vb = c.a.values[i], c.b.values[j]
        it = by_a.get(i)
        ans = _parse_answer(answers.get(it.item_id, {}).get(ANSWER_COL)) if it else None
        agreed_value = va.value
        if va.value is not None and vb.value is not None and _decimals(vb.value) > _decimals(va.value):
            agreed_value = vb.value
        if it is None or (it.kind == "rule_flag" and ans in (None, "keep")):
            out.append(tag(va, LabelSource.DOUBLE_READ_AGREED, value=agreed_value))
        elif ans == "drop":
            continue
        elif ans is None:
            unresolved.append(it.item_id)
        elif it.kind == "unit_disagreement":
            if ans in ("a", "b"):
                unit = (va if ans == "a" else vb).unit_as_printed
            else:
                unit = None if str(ans).lower() in ("none", "null") else str(ans)
            out.append(tag(va, LabelSource.ADJUDICATED_BY_ITORO, value=agreed_value,
                           unit_as_printed=unit))
        elif isinstance(ans, float):
            out.append(tag(va, LabelSource.ADJUDICATED_BY_ITORO, value=ans,
                           flags=[f for f in va.flags if f != "illegible"]))
        elif ans == "keep" and it.kind == "value_disagreement":
            bad.append((it.item_id, "say which number is right, not 'keep'"))
        else:
            bad.append((it.item_id, f"can't use answer {ans!r}"))

    # 2. Same number, different conditions: the chosen reader's value as a whole.
    for it in c.items:
        if it.kind != "condition_disagreement":
            continue
        ans = _parse_answer(answers.get(it.item_id, {}).get(ANSWER_COL))
        if ans is None:
            unresolved.append(it.item_id)
        elif ans in ("a", "b"):
            out.append(tag(c.a.values[it.a] if ans == "a" else c.b.values[it.b],
                           LabelSource.ADJUDICATED_BY_ITORO))
        elif ans != "drop":
            bad.append((it.item_id, f"answer 'a', 'b' or 'drop', not {ans!r}"))

    # 3. Values only one reader found.
    for it in c.items:
        if it.kind not in ("only_a", "only_b"):
            continue
        v = c.a.values[it.a] if it.kind == "only_a" else c.b.values[it.b]
        ans = _parse_answer(answers.get(it.item_id, {}).get(ANSWER_COL))
        if ans is None:
            unresolved.append(it.item_id)
        elif ans == "keep":
            out.append(tag(v, LabelSource.ADJUDICATED_BY_ITORO))
        elif isinstance(ans, float):
            out.append(tag(v, LabelSource.ADJUDICATED_BY_ITORO, value=ans,
                           flags=[f for f in v.flags if f != "illegible"]))
        elif ans != "drop":
            bad.append((it.item_id, f"can't use answer {ans!r}"))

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
                 "disagreements adjudicated by Itoro; see label_source."})
