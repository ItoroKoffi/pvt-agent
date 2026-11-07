"""
The agent's tools.

A Toolbox holds everything one run needs (the report's pages, the search
index, the working record) and exposes one method per tool. TOOL_SPECS are
the OpenAI-format definitions sent to AGENT_MODEL; Toolbox.call(name, args)
runs one tool and always returns a JSON-serialisable dict. A failed tool
returns {"error": "..."} instead of raising, so the model can read the
problem and try again.

Tools:
  page_index(only_todo)             every page's heading, table yes/no, PVT terms
                                    and whether it was extracted or skipped
  skip_page(page, reason)           a table page deliberately not extracted
  search_report(query, k)           BM25 page search over the OCR text
  read_page_text(page)              OCR text of one page
  extract_from_page(page, focus, target)
                                    page image + OCR hint -> extractor model
                                    -> candidate values c1, c2, ... (not yet
                                    in the record); a target (value id,
                                    property and/or row pressure) returns
                                    only those values
  add_values(candidate_ids | page)  candidates -> working record (duplicates of
                                    values already there are skipped)
  update_value / remove_value       change the record by value id
  list_values(page, property)       look at the record
  run_checks()                      R1-R11, findings by value id
  convert_units, correlation_estimate, correct_dl_to_separator
  ask_user(question)                a person (interactive) or an escalation (eval)
  submit(notes)                     end the run; it runs the checks itself (no unflagged errors)
                                    and once every table page is extracted or skipped

list_values is not in the original tool list: without it the model would
have to remember ids from earlier tool results to update a value.

Rereads. A page may be extracted once and reread MAX_REREADS more times.
After that a reread is refused unless its target is a value that the last
run_checks named (dev run 34/10-7: four rereads of one page to settle
single digits used a fifth of the step budget).

Coverage. page_index lists the pages that look like PVT tables
(agent.coverage). submit is refused while one of them is neither
extracted nor skipped with a reason (dev tuning round 1: the 34/10-7 run
never extracted two pages that hold target values).

Re-extraction and duplicates. A new reading of a page replaces the
earlier candidates of that page that were not added yet and that it read
again (same property and row pressure); candidates it did not cover stay.
add_values skips a candidate that repeats a value already in the record.
(Dev run 6407/9-1: pp.8 and 9 were read twice, both readings were added
by page, and 89 remove_value calls followed. Replacing every pending
candidate instead lost 25 values on 34/10-7, when a focused reread of the
viscosity column replaced the full reading of the DL table.)

Failed extractions. An extractor reply that is empty, cut off at
MAX_EXTRACTOR_TOKENS, not JSON, or an LLM error is a failed extraction:
it is logged, the page does not count as extracted, and the agent may
retry it once; after a second failure it is told to skip the page.

Page text. Before a page is extracted, read_page_text of it is refused
after MAX_TEXT_READS reads (dev run 6407/9-1, round 2: 21 steps of
read_page_text on the same pages, re-read as their texts were compacted,
before the first extraction). Once it is extracted, only
MAX_TEXT_READS_AFTER_EXTRACTION more reads are allowed for the rest of the
run (agent v2): a doubt about a value read from the image is settled by a
targeted reread of the image, not by the OCR text.

Compaction. Once the model has acted on a tool result (is_used), the
harness swaps it for summarize(...), a one-line summary that keeps what
is still needed (pages found and their headings, candidate ids not added
yet), so long runs don't carry every page transcription in the context.
"Acted on" is per tool: a page's OCR text once that page was extracted,
an extraction once all its candidates were added, a check once a newer
check ran; anything else after OLD_AFTER_STEPS steps. (Dev tuning round
1: compacting every result right after the model's next reply made it
reread the same pages in a loop, 69 read_page_text calls on 6407/9-1.)
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict
from typing import Any, Literal

from pvt_agent import llm
from pvt_agent.agent.coverage import PageInfo, index_pages
from pvt_agent.agent.prompts import (
    EXTRACTION_FOCUS,
    EXTRACTION_PROMPT,
    EXTRACTION_TARGET,
    OCR_HINT,
)
from pvt_agent.agent.state import RecordError, WorkingRecord, describe
from pvt_agent.labeling import parse_reader_b_reply
from pvt_agent.retrieval import Retriever
from pvt_agent.schema import PVTProperty as P
from pvt_agent.schema import PVTValue
from pvt_agent.schema import TestType as TT  # noqa: N814
from pvt_agent.validation import correlations as corr
from pvt_agent.validation.rules import Severity, run_checks
from pvt_agent.validation.units import PROPERTY_KINDS, Kind, convert

Mode = Literal["interactive", "eval"]

PAGE_TEXT_CHARS = 5000  # read_page_text: enough for a dense table page
OCR_HINT_CHARS = 4000  # extract_from_page: OCR hint sent with the image
MAX_FINDINGS = 40  # run_checks: errors/warnings returned to the model
MAX_REREADS = 2  # extract_from_page: rereads per page without a check naming the value
MAX_TEXT_READS = 2  # read_page_text: reads of a page before its first extraction
MAX_TEXT_READS_AFTER_EXTRACTION = 1  # read_page_text: reads of a page once it is extracted (v2)
# extract_from_page: completion-token cap per extractor call (reasoning
# included). The largest dev call that returned an answer used 28k; calls
# that ran on to the 131k model limit returned nothing (3 of 22 Mistral
# calls and 1 nemotron call in tuning round 2) and cost up to $0.31 each.
MAX_EXTRACTOR_TOKENS = 40_000
MAX_FAILED_EXTRACTIONS = 2  # per page: a failed extraction may be retried once
PENDING_LINES = 8  # summarize: candidates not yet added, shown in full up to this many
OLD_AFTER_STEPS = 4  # is_used: any result this many steps old counts as used
HEADING_CHARS = 120  # summarize: start of a page's OCR text kept as its heading
USER_UNAVAILABLE = "user unavailable, record the ambiguity in flags"

# Correlations the agent may call, by name (all from validation.correlations).
CORRELATIONS: dict[str, Callable[..., corr.Estimate]] = {
    "standing_pb": corr.standing_pb, "standing_rs": corr.standing_rs,
    "standing_bo": corr.standing_bo, "vb_gas_sg_100psig": corr.vb_gas_sg_100psig,
    "vb_pb": corr.vb_pb, "vb_rs": corr.vb_rs, "vb_bo_saturated": corr.vb_bo_saturated,
    "br_dead_oil_viscosity": corr.br_dead_oil_viscosity,
    "br_live_oil_viscosity": corr.br_live_oil_viscosity,
}


class Toolbox:
    """The tools for one run on one report.

    Args:
        report_id: the report (already checked against the split rule).
        store: a PageStore (or anything with texts/text/page_count/image_path).
        record: the working record the tools change.
        mode: "interactive" (ask_user prompts at the terminal) or "eval".
        chat_fn: llm.chat, or a fake for tests; used by extract_from_page.
        ask_fn: how ask_user reaches a person in interactive mode.
        on_event: called as on_event(kind, payload) for the trace
            (extractor calls, escalations).
    """

    def __init__(self, report_id: str, store: Any, record: WorkingRecord, mode: Mode = "eval",
                 chat_fn: Callable[..., llm.ChatResult] = llm.chat,
                 ask_fn: Callable[[str], str] = input,
                 on_event: Callable[[str, dict[str, Any]], None] | None = None) -> None:
        self.report_id, self.store, self.record, self.mode = report_id, store, record, mode
        self.chat_fn, self.ask_fn = chat_fn, ask_fn
        self.on_event = on_event or (lambda kind, payload: None)
        self.retriever = Retriever(store)
        self.candidates: dict[str, PVTValue] = {}  # extracted, not added yet
        self.added_as: dict[str, str] = {}  # candidate id -> value id it became
        self._next_candidate = 1
        self.extractions: dict[int, int] = {}  # page -> extract_from_page calls
        self.skipped: dict[int, str] = {}  # page -> reason, from skip_page
        self.text_reads: dict[int, int] = {}  # page -> read_page_text calls before extraction
        self.text_reads_after: dict[int, int] = {}  # page -> read_page_text calls after it
        self.failed: dict[int, int] = {}  # page -> failed extractions
        self._listed: dict[tuple[Any, Any], tuple[int, int]] = {}  # list_values args -> (version, step)
        self._pages: list[PageInfo] | None = None  # page_index, built on first use
        self.flagged: set[str] = set()  # value ids named by the last run_checks
        # For is_used: the harness sets `step` before each agent call.
        self.step = 0
        self.extracted_at: dict[int, int] = {}  # page -> step of its last extraction
        self.checked_at = 0  # step of the last run_checks
        self.submitted = False
        self.escalations: list[str] = []
        self.notes: str | None = None  # from submit
        self.cost = 0.0  # extractor cost, USD (the harness adds the agent's own)
        self.extractor_models: set[str] = set()  # model ids the extractor replies named

    # -- dispatch ---------------------------------------------------------------

    def call(self, name: str, args: dict[str, Any] | None) -> dict[str, Any]:
        """Run one tool by name. Errors come back as {"error": ...}."""
        fn = getattr(self, f"tool_{name}", None)
        if fn is None:
            return {"error": f"unknown tool {name!r}"}
        if args is None:
            return {"error": "arguments were not valid JSON; send a JSON object"}
        try:
            return fn(**args)
        except TypeError as exc:  # wrong or missing arguments
            return {"error": f"bad arguments for {name}: {exc}"}
        except (RecordError, ValueError, IndexError, KeyError) as exc:
            return {"error": str(exc)}

    # -- finding ------------------------------------------------------------------

    def tool_page_index(self, only_todo: bool = False) -> dict[str, Any]:
        rows = []
        for p in self.page_infos():
            if not p.has_targets and not (only_todo is False and p.page in self.extractions):
                continue
            status = self._page_status(p.page)
            if only_todo and status != "todo":
                continue
            rows.append({"page": p.page, "status": status, "terms": list(p.terms),
                         "numbers": p.numbers, "heading": p.heading})
        others = [p.page for p in self.page_infos() if not p.has_targets
                  and p.page not in self.extractions]
        out: dict[str, Any] = {"table_pages": rows, "todo": self.todo_pages()}
        if not only_todo:
            out["other_pages"] = (f"{len(others)} pages without a PVT table in their OCR text "
                                  f"(prose, plots, blank): {others}")
        return out

    def tool_skip_page(self, page: int, reason: str) -> dict[str, Any]:
        page = int(page)
        if not reason or not reason.strip():
            return {"error": "give a reason, e.g. 'gas composition only'"}
        if not 1 <= page <= len(self.page_infos()):
            return {"error": f"pages are 1-{len(self.page_infos())}"}
        self.skipped[page] = reason.strip()
        return {"skipped": page, "todo": self.todo_pages()}

    def page_infos(self) -> list[PageInfo]:
        """The page index (agent.coverage), built once per run."""
        if self._pages is None:
            self._pages = index_pages(self.store.texts(self.report_id))
        return self._pages

    def todo_pages(self) -> list[int]:
        """Table pages with PVT terms that were neither extracted nor skipped."""
        return [p.page for p in self.page_infos()
                if p.has_targets and self._page_status(p.page) == "todo"]

    def _page_status(self, page: int) -> str:
        if page in self.extractions:
            return "extracted"
        if page in self.skipped:
            return f"skipped: {self.skipped[page]}"
        return "todo"

    def tool_search_report(self, query: str, k: int = 5) -> dict[str, Any]:
        hits = self.retriever.search(self.report_id, query, k=min(int(k), 10))
        return {"hits": [{"page": h.page, "score": round(h.score, 2), "snippet": h.snippet}
                         for h in hits]}

    def tool_read_page_text(self, page: int) -> dict[str, Any]:
        page = int(page)
        if page in self.extractions:
            after = self.text_reads_after.get(page, 0)
            if after >= MAX_TEXT_READS_AFTER_EXTRACTION:
                return {"error": f"p.{page} is extracted and its text was read again already. "
                        "To check a value, extract_from_page with a target "
                        '{"value_id": ...}; otherwise move on.'}
            self.text_reads_after[page] = after + 1
            return self._page_text(page)
        reads = self.text_reads.get(page, 0)
        if reads >= MAX_TEXT_READS:
            heading = self.page_infos()[page - 1].heading
            return {"error": f"p.{page} text was already read {reads} times (heading: "
                    f"\"{heading}\"). Decide now: extract_from_page({page}) or "
                    f"skip_page({page}, reason)."}
        self.text_reads[page] = reads + 1
        return self._page_text(page)

    def _page_text(self, page: int) -> dict[str, Any]:
        text = self.store.text(self.report_id, page)
        out = {"page": page, "text": text[:PAGE_TEXT_CHARS]}
        if len(text) > PAGE_TEXT_CHARS:
            out["truncated"] = f"first {PAGE_TEXT_CHARS} of {len(text)} characters"
        return out

    # -- extracting ---------------------------------------------------------------

    def tool_extract_from_page(self, page: int, focus: str | None = None,
                               target: dict[str, Any] | None = None) -> dict[str, Any]:
        page = int(page)
        n_pages = self.store.page_count(self.report_id)
        if not 1 <= page <= n_pages:
            return {"error": f"pages are 1-{n_pages}"}
        want = self._target(page, target) if target else None
        rereads = self.extractions.get(page, 0)
        if rereads > MAX_REREADS and not (want and want.flagged):
            return {"error": f"p.{page} was already read once and reread {rereads - 1} times. "
                    "Another reread needs a target naming a value from the last run_checks, "
                    'e.g. target {"value_id": "v12"}; otherwise flag the doubt and move on.'}
        if self.failed.get(page, 0) >= MAX_FAILED_EXTRACTIONS:
            return {"error": f"extraction of p.{page} already failed {self.failed[page]} times; "
                    f'skip_page({page}, "extraction failed") and move on'}
        prompt = EXTRACTION_PROMPT
        if focus:
            prompt += "\n" + EXTRACTION_FOCUS.format(focus=focus)
        if want:
            prompt += "\n" + EXTRACTION_TARGET.format(target=want.text)
        prompt += "\n" + OCR_HINT.format(ocr=self.store.text(self.report_id, page)[:OCR_HINT_CHARS])
        png = self.store.image_path(self.report_id, page)
        # model=None: the extractor for the current mode (DEV_EXTRACTOR_MODEL,
        # falling back to EXTRACTOR_MODEL when rate-limited; EXTRACTOR_MODEL
        # with --final). See llm.chat.
        try:
            result = self.chat_fn([llm.image_message(png, prompt)], model=None,
                                  max_tokens=MAX_EXTRACTOR_TOKENS,
                                  response_format={"type": "json_object"})
        except llm.LLMError as exc:  # e.g. rate limits in final mode, which has no fallback
            return self._failed_extraction(page, f"the extractor call failed: {exc}"[:200])
        self.cost += result.cost or 0.0
        self.extractor_models.add(result.model)
        self.on_event("extractor_call", {
            "page": page, "focus": focus, "target": target, "model": result.model,
            "prompt_tokens": result.prompt_tokens, "completion_tokens": result.completion_tokens,
            "finish_reason": result.finish_reason, "cost": result.cost, "reply": result.text})
        if result.finish_reason == "length" or not (result.text or "").strip():
            return self._failed_extraction(
                page, f"the reply was empty or cut off at {MAX_EXTRACTOR_TOKENS} tokens")
        try:
            values, rejects = parse_reader_b_reply(result.text or "", self.report_id, page)
        except json.JSONDecodeError as exc:
            return self._failed_extraction(page, f"the reply was not JSON ({exc})")
        self.extractions[page] = rereads + 1
        self.extracted_at[page] = self.step
        self.text_reads[page] = 0
        # The prompt asks for the target only; the filter makes sure, so a
        # reread never floods the context with the whole page again.
        dropped = 0
        if want:
            kept = [v for v in values if want.matches(v)]
            dropped, values = len(values) - len(kept), kept
        # CCE relative volume only. A DL "relative total volume" column is
        # easy to take for it and is not a target (CONVENTIONS.md,
        # dl_relative_total_volume); the prompt says so, but the dev
        # extractor still sent 9 such values on 6407/9-1 p.9.
        not_cce = [v for v in values if v.property == P.RELATIVE_VOLUME and v.test_type == TT.DL]
        values = [v for v in values if v not in not_cce]
        # This reading replaces the earlier pending candidates it read again
        # (same property and row), so add_values by page can't add both;
        # a focused reading of one column leaves the other columns' alone.
        replaced = [c for c, old in self.candidates.items() if old.provenance.page == page
                    and any(_same_row(old, new) for new in values)]
        for c in replaced:
            del self.candidates[c]
        lines = []
        for v in values:
            cid = f"c{self._next_candidate}"
            self._next_candidate += 1
            self.candidates[cid] = v
            lines.append(describe(cid, v))
        out: dict[str, Any] = {"page": page, "model": result.model, "candidates": lines}
        if rereads:
            out["reread"] = f"{rereads} of {MAX_REREADS} free rereads of p.{page} used"
        if want:
            out["target"] = want.text
            if dropped:
                out["outside_target"] = f"{dropped} other values left out"
        if replaced:
            out["replaced"] = (f"{len(replaced)} pending candidates of an earlier reading of "
                               f"p.{page} were read again and dropped ({', '.join(replaced)})")
        kept = [c for c, v in self.candidates.items()
                if v.provenance.page == page and c not in self._new_ids(lines)]
        if kept:
            out["still_pending"] = f"{len(kept)} earlier candidates of p.{page} not added yet"
        if rejects or not_cce:
            out["rejected"] = [r.error[:160] for r in rejects] + (
                [f"{len(not_cce)} DL relative_volume values left out: relative_volume is CCE "
                 "only, and DL relative total volume is not a target"] if not_cce else [])
        return out

    def _failed_extraction(self, page: int, why: str) -> dict[str, Any]:
        """Log a failed extraction of `page` and tell the agent what it may do."""
        self.failed[page] = self.failed.get(page, 0) + 1
        self.on_event("extraction_failed", {"page": page, "why": why, "failures": self.failed[page]})
        if self.failed[page] < MAX_FAILED_EXTRACTIONS:
            return {"error": f"extraction of p.{page} failed: {why}. Nothing was read; you may "
                    "retry this page once (a narrower focus helps)."}
        return {"error": f"extraction of p.{page} failed again: {why}. "
                f'skip_page({page}, "extraction failed") and move on.'}

    @staticmethod
    def _new_ids(lines: list[str]) -> set[str]:
        return {line.split(" ", 1)[0] for line in lines}

    def pending_by_page(self) -> dict[int, int]:
        """Candidates not added yet, counted per page."""
        out: dict[int, int] = {}
        for v in self.candidates.values():
            out[v.provenance.page] = out.get(v.provenance.page, 0) + 1
        return dict(sorted(out.items()))

    def _target(self, page: int, target: dict[str, Any]) -> _Target:
        """Resolve a target {value_id | property, pressure} for a reread of `page`."""
        unknown = set(target) - {"value_id", "property", "pressure"}
        if unknown:
            raise ValueError(f"target keys are value_id, property, pressure; not {sorted(unknown)}")
        prop, pressure = target.get("property"), target.get("pressure")
        vid = target.get("value_id")
        if vid:
            v = self.record.get(vid)
            if page != v.provenance.page and page not in v.provenance.also_on_pages:
                raise ValueError(f"{vid} is from p.{v.provenance.page}, not p.{page}")
            prop = prop or v.property.value
            if pressure is None and v.pressure:
                pressure = v.pressure.value
        if prop is not None:
            P(prop)  # unknown property names raise ValueError
        if prop is None and pressure is None:
            raise ValueError("a target needs value_id, property or pressure")
        pressure = None if pressure is None else float(pressure)
        flagged = any(
            (vid == fid) or (
                self.record.get(fid).provenance.page == page
                and (prop is None or self.record.get(fid).property.value == prop)
                and (pressure is None or _same_pressure(self.record.get(fid), pressure)))
            for fid in self.flagged if fid in self.record.ids())
        return _Target(prop, pressure, flagged)

    # -- the working record ---------------------------------------------------------

    def tool_add_values(self, reason: str, candidate_ids: list[str] | None = None,
                        page: int | None = None) -> dict[str, Any]:
        if candidate_ids is None and page is None:
            return {"error": "give candidate_ids or page"}
        ids = list(candidate_ids or [])
        if page is not None:
            ids += [c for c, v in self.candidates.items() if v.provenance.page == int(page)
                    and c not in ids]
        unknown = [c for c in ids if c not in self.candidates]
        if unknown:
            return {"error": f"unknown or already added candidates: {unknown}"}
        duplicates = self._duplicates(ids)
        fresh = [c for c in ids if c not in duplicates]
        new = self.record.add([self.candidates[c] for c in fresh], reason) if fresh else []
        for c, vid in [*zip(fresh, new), *duplicates.items()]:
            del self.candidates[c]
            self.added_as[c] = vid
        out: dict[str, Any] = {"added": dict(zip(fresh, new)), "record_size": len(self.record)}
        if duplicates:
            out["duplicates_skipped"] = {c: f"same as {vid}" for c, vid in duplicates.items()}
        return out

    def _duplicates(self, cids: list[str]) -> dict[str, str]:
        """Candidates that repeat a record value: candidate id -> value id.

        Same property, test type, row pressure, page and number. The number
        is part of the key because one table row can hold two values of one
        property (6407/9-1 p.11: GOR per separator barrel and per stock-tank
        barrel; four tests each with a 0 psig gas gravity). Each record
        value absorbs at most one candidate, so a row printing 197 twice
        stays two values when its page is read again.
        """
        free = {vid: self.record.get(vid) for vid in self.record.ids()}
        out: dict[str, str] = {}
        for c in cids:
            v = self.candidates[c]
            match = next((vid for vid, r in free.items() if same_value(v, r)), None)
            if match:
                out[c] = match
                del free[match]
        return out

    def tool_update_value(self, value_id: str, changes: dict[str, Any], reason: str) -> dict[str, Any]:
        v = self.record.update(value_id, changes, reason)
        return {"updated": describe(value_id, v)}

    def tool_remove_value(self, value_id: str, reason: str) -> dict[str, Any]:
        self.record.remove(value_id, reason)
        return {"removed": value_id, "record_size": len(self.record)}

    def tool_list_values(self, page: int | None = None, property: str | None = None) -> dict[str, Any]:
        # Dev runs (round 2) spent up to 7 steps listing an unchanged record.
        key = (page, property)
        if key in self._listed and self._listed[key][0] == self.record.version:
            return {"unchanged": f"no changes since step {self._listed[key][1]}, when you listed "
                    "these values; act on them (update, run_checks, submit) instead of listing"}
        self._listed[key] = (self.record.version, self.step)
        lines = [describe(vid, self.record.get(vid)) for vid in self.record.ids()
                 if (page is None or self.record.get(vid).provenance.page == int(page))
                 and (property is None or self.record.get(vid).property.value == property)]
        return {"values": lines, "count": len(lines)}

    # -- checking -------------------------------------------------------------------

    def tool_run_checks(self) -> dict[str, Any]:
        ids = self.record.ids()
        report = run_checks(self.record.to_record(created_by="pvt-agent (working)"), ocr=self._ocr)
        self.checked_at = self.step
        findings = [{"rule": r.rule_id, "severity": r.severity.value, "message": r.message,
                     "values": [ids[i] for i in r.values], "action": r.suggested_action.value}
                    | ({"target": {"value_id": ids[r.values[0]]}} if r.target else {})
                    for r in report.results if r.severity != Severity.INFO]
        self.flagged = {vid for f in findings for vid in f["values"]}
        findings.sort(key=lambda f: f["severity"] != "error")  # errors first
        out: dict[str, Any] = {
            "errors": sum(f["severity"] == "error" for f in findings),
            "warnings": sum(f["severity"] == "warn" for f in findings),
            "info": len(report.results) - len(findings),
            "findings": findings[:MAX_FINDINGS]}
        if len(findings) > MAX_FINDINGS:
            out["more"] = f"{len(findings) - MAX_FINDINGS} more not shown; fix these first"
        return out

    def tool_convert_units(self, value: float, unit: str, kind: str,
                           assume_gauge: str | None = None) -> dict[str, Any]:
        k = Kind(kind)
        c = convert(float(value), unit, k, assume_gauge=assume_gauge)  # type: ignore[arg-type]
        return {"ok": c.ok, "value": c.value, "unit": c.unit, "problem": c.problem,
                "flags": list(c.flags)}

    def tool_correlation_estimate(self, correlation: str, inputs: dict[str, float]) -> dict[str, Any]:
        fn = CORRELATIONS.get(correlation)
        if fn is None:
            return {"error": f"unknown correlation; choose from {sorted(CORRELATIONS)}"}
        est = fn(**{k: float(v) for k, v in inputs.items()})
        return {**asdict(est), "note": "a sanity check only; never replaces a printed value"}

    def tool_correct_dl_to_separator(self, bofb: float, rsfb: float,
                                     pb_psia: float | None = None) -> dict[str, Any]:
        """Correct the record's DL Rs/Bo rows (field units) to separator basis."""
        rows: dict[float, dict[str, float]] = {}
        for vid in self.record.ids():
            v = self.record.get(vid)
            if v.test_type != TT.DL or v.property not in (P.SOLUTION_GOR, P.OIL_FVF) or not v.pressure:
                continue
            p = convert(v.pressure.value, v.pressure.unit, Kind.PRESSURE, assume_gauge="gauge")
            x = convert(v.value, v.unit_as_printed, PROPERTY_KINDS[v.property], description=v.basis)
            if p.ok and x.ok:
                key = "rs" if v.property == P.SOLUTION_GOR else "bo"
                rows.setdefault(round(p.value, 1), {})[key] = x.value
        dl = [corr.DLRow(p, r["rs"], r["bo"]) for p, r in sorted(rows.items(), reverse=True)
              if "rs" in r and "bo" in r]
        if not dl:
            return {"error": "no DL rows with both Rs and Bo (and convertible units) in the record"}
        out = corr.correct_dl_to_separator(dl, float(bofb), float(rsfb), pb_psia)
        return {"units": "psia, scf/STB, rb/STB",
                "rows": [{"pressure": r.pressure, "rs": round(r.rs, 1), "bo": round(r.bo, 4),
                          "flags": list(r.flags)} for r in out],
                "note": "for checking a printed corrected table; do not add these to the record"}

    # -- people and the end ---------------------------------------------------------

    def tool_ask_user(self, question: str) -> dict[str, Any]:
        if self.mode == "interactive":
            return {"answer": self.ask_fn(f"\n[agent asks] {question}\n> ")}
        self.escalations.append(question)
        self.on_event("escalation", {"question": question})
        return {"answer": USER_UNAVAILABLE}

    def tool_submit(self, notes: str | None = None) -> dict[str, Any]:
        if len(self.record) == 0:
            return {"error": "the record is empty"}
        # submit runs the checks itself on the record as it is now, so an
        # edit after the last run_checks can't slip through unchecked. (It
        # used to require a run_checks after the last edit: both round-2
        # dev runs made a last fix in the submitting reply and were refused
        # with no step left, although the checks would have passed.)
        ids = self.record.ids()
        report = run_checks(self.record.to_record(created_by="pvt-agent (working)"), ocr=self._ocr)
        unflagged = []
        for r in report.errors:
            vals = [self.record.get(ids[i]) for i in r.values]
            if not any(f.startswith("unresolved") for v in vals for f in v.flags):
                unflagged.append(f"{r.rule_id} on {[ids[i] for i in r.values]}: {r.message[:120]}")
        if unflagged:
            return {"error": "these errors need an 'unresolved: <why>' flag on one of their "
                             "values (update_value flags) or a fix", "errors": unflagged}
        todo = self.todo_pages()
        if todo:
            return {"error": f"table pages {todo} were neither extracted nor skipped: "
                    "extract_from_page each, or skip_page(page, reason) if it holds no target "
                    "values (see page_index for their headings)"}
        self.submitted = True
        self.notes = notes
        return {"submitted": True, "values": len(self.record),
                "warnings_left": len(report.warnings)}

    def _ocr(self, page: int) -> str:
        """OCR text of a page, for rule R11."""
        return self.store.text(self.report_id, page)

    # -- compaction -------------------------------------------------------------------

    def is_used(self, name: str, args: dict[str, Any] | None, result: dict[str, Any],
                at_step: int) -> bool:
        """Has the model acted on this result (from step `at_step`) by now
        (self.step)? Only then does the harness summarise it."""
        age = self.step - at_step
        if age < 1:
            return False  # the model hasn't seen it yet
        if age >= OLD_AFTER_STEPS or "error" in result:
            return True
        if name == "read_page_text":
            return self.extracted_at.get(int(result["page"]), -1) >= at_step
        if name == "extract_from_page":
            return not any(line.split(" ", 1)[0] in self.candidates
                           for line in result["candidates"])
        if name == "run_checks":
            return self.checked_at > at_step
        if name in ("list_values", "page_index"):
            return age >= 2
        return False

    def summarize(self, name: str, args: dict[str, Any] | None,
                  result: dict[str, Any]) -> str:
        """A one-line stand-in for a tool result the model has already acted on.

        It keeps what the model may still need: the pages a search found,
        and for an extraction the candidate ids not added yet (in full when
        there are few). Errors and other short results are kept as they are
        by the harness, which only compacts long results.
        """
        args = args or {}
        if "error" in result:
            return f"[used] {name} error: {result['error'][:200]}"
        if name == "search_report":
            pages = " | ".join(f"p.{h['page']} ({h['score']}): {h['snippet'][:60]}"
                               for h in result["hits"])
            return f'[used] search_report "{args.get("query", "")}": {pages or "no hits"}'
        if name == "read_page_text":
            # The heading tells the model later what the page holds, so it
            # doesn't read the page again just to find out.
            heading = " ".join(result["text"].split())[:HEADING_CHARS]
            extracted = (" (extracted since)" if result["page"] in self.extracted_at else "")
            return (f"[used] OCR text of p.{result['page']}{extracted} began: \"{heading}\"; "
                    "call read_page_text again for the rest")
        if name == "extract_from_page":
            cids = [line.split(" ", 1)[0] for line in result["candidates"]]
            added = [f"{c}->{self.added_as[c]}" for c in cids if c in self.added_as]
            pending = [c for c in cids if c in self.candidates]
            text = f"[used] extract_from_page p.{result['page']}: {len(cids)} candidates"
            if result.get("target"):
                text += f" (target {result['target']})"
            text += f"; {len(added)} added" + (f" ({', '.join(added)})" if added else "")
            if pending and len(pending) <= PENDING_LINES:
                text += "; not added: " + " | ".join(describe(c, self.candidates[c])
                                                     for c in pending)
            elif pending:
                text += f"; {len(pending)} not added: {', '.join(pending)}"
            return text
        if name == "run_checks":
            rules: dict[str, int] = {}
            for f in result["findings"]:
                rules[f["rule"]] = rules.get(f["rule"], 0) + 1
            return (f"[used] run_checks (an earlier version of the record): {result['errors']} "
                    f"errors, {result['warnings']} warnings by rule {rules}; run_checks again "
                    "for current findings")
        if name == "page_index":
            todo = self.todo_pages()
            return (f"[used] page_index: {len(result['table_pages'])} table pages; "
                    f"todo now: {todo or 'none'}; call page_index again for headings")
        if name == "list_values":
            return f"[used] list_values {args or ''}: {result['count']} values; list again if needed"
        return f"[used] {name}: " + json.dumps(result, default=str)[:300]


class _Target:
    """What a targeted reread asks for: one property, one row, or both."""

    def __init__(self, prop: str | None, pressure: float | None, flagged: bool) -> None:
        self.prop, self.pressure, self.flagged = prop, pressure, flagged

    @property
    def text(self) -> str:
        parts = [self.prop] if self.prop else ["every property"]
        if self.pressure is not None:
            parts.append(f"in the row at pressure {self.pressure:g}")
        return " ".join(parts)

    def matches(self, v: PVTValue) -> bool:
        return ((self.prop is None or v.property.value == self.prop)
                and (self.pressure is None or _same_pressure(v, self.pressure)))


def _same_row(a: PVTValue, b: PVTValue) -> bool:
    """Same property in the same table row (row pressure), for replacing
    candidates on a new reading of a page. The test type is not compared:
    a reread may correct it."""
    if a.property != b.property or (a.pressure is None) != (b.pressure is None):
        return False
    return a.pressure is None or _same_pressure(b, a.pressure.value)


def same_value(a: PVTValue, b: PVTValue) -> bool:
    """add_values duplicate key: property, test type, page, row pressure and
    number. Units are not compared: two readings of one page may spell the
    same printed unit differently ("PSI Gauge" / "psig")."""
    if (a.property, a.test_type, a.provenance.page) != (b.property, b.test_type, b.provenance.page):
        return False
    if (a.pressure is None) != (b.pressure is None):
        return False
    if a.pressure is not None and not _same_pressure(b, a.pressure.value):
        return False
    return a.value == b.value


def _same_pressure(v: PVTValue, pressure: float) -> bool:
    """True if v's printed row pressure is `pressure` (same printed units, so a
    plain number comparison; the tolerance absorbs 87.0 vs 87)."""
    return v.pressure is not None and abs(v.pressure.value - pressure) <= max(
        0.01, 0.001 * abs(pressure))


# --------------------------------------------------------------------------
# Tool definitions for the model
# --------------------------------------------------------------------------


def _fn(name: str, description: str, properties: dict[str, Any],
        required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties,
                       "required": required or []}}}


_REASON = {"type": "string", "description": "why (logged with the change)"}

TOOL_SPECS: list[dict[str, Any]] = [
    _fn("page_index", "Every page that looks like a PVT table (from its OCR text): heading, "
        "kinds of data it mentions, and status extracted / skipped / todo. Use it first to "
        "plan, and before submit to find table pages not yet handled.",
        {"only_todo": {"type": "boolean", "default": False,
                       "description": "list only the pages still to do"}}),
    _fn("skip_page", "Mark a table page as deliberately not extracted (e.g. composition, "
        "plot, prose), with the reason. submit needs every table page extracted or skipped.",
        {"page": {"type": "integer"}, "reason": {"type": "string"}}, ["page", "reason"]),
    _fn("search_report", "BM25 search over the report's OCR text; returns pages with snippets.",
        {"query": {"type": "string"}, "k": {"type": "integer", "default": 5}}, ["query"]),
    _fn("read_page_text", "OCR text of one page (1-based). Noisy; the image is the authority.",
        {"page": {"type": "integer"}}, ["page"]),
    _fn("extract_from_page", "Read one page image with the extractor model. Returns candidate "
        "values c1, c2, ... that are NOT yet in the record; add them with add_values.",
        {"page": {"type": "integer"},
         "focus": {"type": "string", "description": "what to look at closely, e.g. a value "
                   "a check flagged"},
         "target": {"type": "object", "description": "a reread of only these values: "
                    '{"value_id": "v12"}, or {"property": ..., "pressure": <row pressure as '
                    'printed>}, or either one. Rereads of a page beyond ' + str(MAX_REREADS)
                    + " need a target that run_checks named.",
                    "properties": {"value_id": {"type": "string"},
                                   "property": {"type": "string"},
                                   "pressure": {"type": "number"}}}}, ["page"]),
    _fn("add_values", "Add extracted candidates to the record, by id or all from a page. "
        "A candidate repeating a record value (same property, test type, pressure, page and "
        "number) is skipped.",
        {"candidate_ids": {"type": "array", "items": {"type": "string"}},
         "page": {"type": "integer"}, "reason": _REASON}, ["reason"]),
    _fn("update_value", "Change fields of one record value. Editable: property, value, "
        "unit_as_printed, test_type, pressure {value, unit} or null, temperature {value, unit} "
        "or null, basis, sample_id, flags (the whole list), page.",
        {"value_id": {"type": "string"}, "changes": {"type": "object"}, "reason": _REASON},
        ["value_id", "changes", "reason"]),
    _fn("remove_value", "Remove one value from the record.",
        {"value_id": {"type": "string"}, "reason": _REASON}, ["value_id", "reason"]),
    _fn("list_values", "List record values (optionally one page or one property).",
        {"page": {"type": "integer"}, "property": {"type": "string"}}),
    _fn("run_checks", "Run validation rules R1-R11 on the record. Returns errors and warnings "
        "with value ids, a suggested action and, for a single value, a reread target.", {}),
    _fn("convert_units", "Convert a value to field units (psia, °F, scf/bbl, bbl/bbl, ft3/scf, "
        "g/cm3, °API, cP, 1/psi).",
        {"value": {"type": "number"}, "unit": {"type": "string"},
         "kind": {"type": "string", "enum": [k.value for k in Kind]},
         "assume_gauge": {"type": "string", "enum": ["gauge", "absolute"]}},
        ["value", "unit", "kind"]),
    _fn("correlation_estimate", "Standing / Vasquez-Beggs / Beggs-Robinson estimate in field "
        "units, as a sanity check. Inputs e.g. {rs, gas_sg, api, temp_f} or {p, ...}.",
        {"correlation": {"type": "string", "enum": sorted(CORRELATIONS)},
         "inputs": {"type": "object"}}, ["correlation", "inputs"]),
    _fn("correct_dl_to_separator", "Correct the record's DL Rs/Bo to separator basis with a "
        "separator test's Bofb and Rsfb (field units), to check a printed corrected table.",
        {"bofb": {"type": "number"}, "rsfb": {"type": "number", "description": "scf/STB"},
         "pb_psia": {"type": "number"}}, ["bofb", "rsfb"]),
    _fn("ask_user", "Ask the engineer a short, specific question about a real ambiguity.",
        {"question": {"type": "string"}}, ["question"]),
    _fn("submit", "Finish. submit runs the checks itself on the current record: every "
        "remaining error needs an 'unresolved: <why>' flag on one of its values, and every "
        "table page must be extracted or skipped.",
        {"notes": {"type": "string"}}),
]
