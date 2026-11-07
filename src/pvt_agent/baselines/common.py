"""
What the two baselines share: the extractor call, multi-page replies, the
run folder, the summary and the CLI.

The baselines are the comparison systems of the evaluation, so they use
exactly what the agent uses where they overlap: the same extractor model
(llm.extractor_model(), i.e. DEV_EXTRACTOR_MODEL or EXTRACTOR_MODEL with
--final), the same EXTRACTION_PROMPT (agent.prompts), the same 40k token
cap per call and the same scorer. They differ only in what the agent adds:
no tools, no validation checks, no retries, no recovery.

One addition is needed because a baseline call covers several pages while
the agent's extractor sees one: MULTI_PAGE_NOTE asks for a "page" field on
every value. A value whose page is missing or not one of the call's pages
is kept with page None, which the scorer counts as wrong provenance; each
run counts these (no_valid_page in summary.json). Provenance file and
method are still set here, not by the model.

Every raw extractor reply is saved to the run folder (replies.jsonl).
"""

from __future__ import annotations

import argparse
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from pvt_agent import llm
from pvt_agent.agent.tools import MAX_EXTRACTOR_TOKENS, same_value
from pvt_agent.eval.score import score
from pvt_agent.labeling import final_path, parse_reader_b_reply
from pvt_agent.pages import PageStore
from pvt_agent.paths import RUNS_DIR
from pvt_agent.run import resolve_report
from pvt_agent.schema import ExtractionMethod, ExtractionRecord, PVTValue
from pvt_agent.splits import load_splits

MULTI_PAGE_NOTE = """\
This request covers several pages of the report, not one. Each page is
marked with its 1-based page number. Add "page": <that number> to every
value, the page on which the value is printed.
"""

# For calls with page images (RAG). The model names each value's image by
# its position in the call, and the code maps that to the PDF page: the
# scans print their own page numbers, which differ from the PDF's (6407/9-1
# p.8 prints "Page 5"), and asking for a page number got the printed one.
IMAGE_NOTE = """\
This request shows {k} page images of the report, labelled Image 1 to
Image {k} in the order they appear. Add "image": <that number> to every
value: the image on which the value is printed. Ignore any page number
printed on the scans; that is the report's own numbering and is not used
here.
"""


@dataclass
class CallLog:
    """Tokens, cost and outcome of every extractor call in a baseline run."""

    calls: list[dict[str, Any]] = field(default_factory=list)

    def add(self, result: llm.ChatResult | None, pages: list[int], error: str | None = None,
            values: int = 0, no_valid_page: int = 0) -> None:
        self.calls.append({
            "pages": pages, "values": values, "no_valid_page": no_valid_page, "error": error,
            "model": result.model if result else None,
            "prompt_tokens": result.prompt_tokens if result else None,
            "completion_tokens": result.completion_tokens if result else None,
            "finish_reason": result.finish_reason if result else None,
            "cost": result.cost if result else None})

    def totals(self) -> dict[str, Any]:
        def total(key: str) -> float:
            return sum(c[key] or 0 for c in self.calls)
        return {"calls": len(self.calls), "failed_calls": sum(bool(c["error"]) for c in self.calls),
                "no_valid_page": int(total("no_valid_page")),
                "truncated_calls": sum(c["finish_reason"] == "length" for c in self.calls),
                "prompt_tokens": int(total("prompt_tokens")),
                "completion_tokens": int(total("completion_tokens")),
                "cost_usd": round(total("cost"), 6),
                "models_used": sorted({c["model"] for c in self.calls if c["model"]})}


def extract(messages: list[dict[str, Any]], report_id: str, pages: list[int],
            method: ExtractionMethod, log: CallLog, by_image: bool = False) -> list[PVTValue]:
    """One extractor call over `pages`; returns its values (none if it failed).

    by_image: the reply names each value's image position (IMAGE_NOTE)
    instead of its page number (MULTI_PAGE_NOTE).

    A failed call (LLM error, empty or cut-off reply, no JSON) is logged and
    gives no values: the baselines don't retry.
    """
    try:
        result = llm.chat(messages, model=llm.extractor_model(), max_tokens=MAX_EXTRACTOR_TOKENS,
                          response_format={"type": "json_object"})
    except llm.LLMError as exc:
        log.add(None, pages, error=str(exc)[:200])
        return []
    if result.finish_reason == "length" or not (result.text or "").strip():
        log.add(result, pages, error=f"empty or cut off at {MAX_EXTRACTOR_TOKENS} tokens")
        return []
    try:
        values = parse_multi_page(result.text or "", report_id, pages, method, by_image)
    except json.JSONDecodeError as exc:
        log.add(result, pages, error=f"not JSON: {exc}")
        return []
    log.add(result, pages, values=len(values),
            no_valid_page=sum(v.provenance.page is None for v in values))
    return values


def merge(merged: list[PVTValue], new: list[PVTValue]) -> int:
    """Append the values of one call to `merged`, dropping repeats of
    values from earlier calls; returns how many were dropped.

    A repeat has the same property, test type, page, row pressure and
    number (agent.tools.same_value, the key add_values uses), and each
    earlier value absorbs at most one repeat. Equal values within one call
    are kept: one row may print the same number twice (two GOR bases).
    """
    earlier, dropped = list(merged), 0
    for v in new:
        match = next((m for m in earlier if same_value(v, m)), None)
        if match is None:
            merged.append(v)
        else:
            earlier.remove(match)
            dropped += 1
    return dropped


def parse_multi_page(text: str, report_id: str, pages: list[int],
                     method: ExtractionMethod, by_image: bool = False) -> list[PVTValue]:
    """Values of a multi-page reply, each on the page the model named.

    With by_image, each item names its image position 1..len(pages)
    ("image"), mapped here to pages[position - 1]; otherwise it names the
    page ("page"). A value whose page is missing or not among `pages`
    (or whose image position is out of range) gets page None: it
    is kept (its number may be right) but its provenance is unknown, never
    guessed. (Dev RAG run, before this: every value of such a call went to
    the call's first page, a quarter of all values on both dev reports.)
    Items that fail the schema are dropped, as parse_reader_b_reply
    reports them.
    """
    data = json.loads(_json_text(text))
    items = data.get("values", []) if isinstance(data, dict) else data
    out: list[PVTValue] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        try:
            n = int(item.pop("image") if by_image else item.get("page"))
        except (TypeError, ValueError, KeyError):
            n = None
        if by_image:
            page = pages[n - 1] if n is not None and 1 <= n <= len(pages) else None
            item.pop("page", None)
        else:
            page = n if n in pages else None
        # parse_reader_b_reply needs a page; the call's first page stands in
        # and is replaced by None right after.
        values, _rejects = parse_reader_b_reply(json.dumps({"values": [item]}), report_id,
                                                page or pages[0])
        for v in values:
            v.provenance.extraction_method = method
            v.provenance.page = page
        out += values
    return out


def _json_text(text: str) -> str:
    """The JSON object in a reply (fences and stray prose removed)."""
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json")
    start, end = text.find("{"), text.rfind("}")
    return text[start:end + 1] if start >= 0 and end > start else text


@dataclass
class BaselineRun:
    """One baseline run on one report: its folder and how it ends."""

    system: str  # "direct" | "rag": the run folder prefix
    report_id: str
    name: str = ""  # the name in all output; defaults to `system`
    run_id: str = ""
    run_dir: Path = Path()

    def __post_init__(self) -> None:
        self.name = self.name or self.system
        self.run_id = f"{self.system}-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"
        self.run_dir = RUNS_DIR / self.run_id
        self.run_dir.mkdir(parents=True, exist_ok=True)
        llm.set_run_id(self.run_id)
        llm.set_reply_log(self.run_dir / "replies.jsonl")

    def finish(self, values: list[PVTValue], log: CallLog, details: dict[str, Any],
               completed_pages: list[int] | None = None) -> ExtractionRecord:
        """Write record.json, summary.json and (if labels exist) score.json.

        completed_pages: the pages of the calls that returned an answer.
        When given, score.json also has "completed_chunks", the score
        against the labels on those pages only, so a cut-off call doesn't
        hide how well the completed ones read.
        """
        info = load_splits().get(self.report_id)  # None only for test doubles
        record = ExtractionRecord(
            report_id=self.report_id, wellbore=info.wellbore if info else None,
            document_name=info.document_name if info else None,
            created_by=f"baseline {self.name} ({llm.extractor_model()})",
            notes=f"run {self.run_id}", values=values)
        record.save(self.run_dir / "record.json")
        summary = {"run_id": self.run_id, "system": self.name, "report_id": self.report_id,
                   "values": len(values), "final_mode": llm.is_final_mode(),
                   "extractor_configured": llm.extractor_model(), **log.totals(), **details,
                   "call_log": log.calls}
        (self.run_dir / "summary.json").write_text(json.dumps(summary, indent=2))
        llm.set_reply_log(None)
        print(f"{self.name}: {len(values)} values, {summary['calls']} calls "
              f"({summary['failed_calls']} failed, {summary['truncated_calls']} cut off), "
              f"{summary['no_valid_page']} without a valid page, "
              f"${summary['cost_usd']:.4f}, "
              f"{summary['prompt_tokens']} + {summary['completion_tokens']} tokens -> {self.run_dir}")
        labels = final_path(self.report_id)
        if labels.exists():
            gold = ExtractionRecord.load(labels)
            s = score(record, gold)
            out = s.summary() | {"system": self.name}
            print(s.table())
            if completed_pages is not None:
                pages = set(completed_pages)
                part = gold.model_copy(update={"values": [
                    v for v in gold.values if v.provenance.page in pages]})
                c = score(record, part).overall.metrics()
                out["completed_chunks"] = {"pages": sorted(pages), **c}
                print(f"recall: {s.overall.completeness or 0:.1%} overall, "
                      f"{c['completeness'] or 0:.1%} on completed chunks "
                      f"({c['gold']} of {s.overall.gold} labeled values are on them)")
            (self.run_dir / "score.json").write_text(json.dumps(out, indent=2))
        return record


def cli(system: str, description: str, name: str | None = None) -> tuple[str, PageStore]:
    """Parse --report / --final / --allow-test, apply the split rule and the
    mode, print the balance; returns the report_id and a PageStore."""
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--report", required=True, help="report_id or wellbore")
    p.add_argument("--final", action="store_true", help="use EXTRACTOR_MODEL (final evaluation)")
    p.add_argument("--allow-test", action="store_true",
                   help="allow a test report (final evaluation only)")
    args = p.parse_args()
    rid = resolve_report(args.report, args.allow_test)
    llm.set_final_mode(args.final)
    llm.print_balance()
    print(f"baseline {name or system}, extractor {llm.extractor_model()}")
    return rid, PageStore(allow_test=args.allow_test)
