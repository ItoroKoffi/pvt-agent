"""Page index, coverage before submit, re-extraction and duplicate values.

Made-up pages only (no report data). The agent is driven by the scripted
fake LLM from test_agent.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pvt_agent import llm
from pvt_agent.agent.coverage import TABLE_MIN_NUMBERS, index_pages
from pvt_agent.agent.state import WorkingRecord
from pvt_agent.agent.tools import MAX_EXTRACTOR_TOKENS, Toolbox
from test_agent import FakeLLM, dl_page, value

LETTERHEAD = "CORE TESTING LABS\nReservoir Fluid Division\n"
DL_TABLE = ("DIFFERENTIAL VAPORIZATION AT 200 F\npressure psig solution gas oil ratio\n"
            + "\n".join(f"{p} {rs} {bo}" for p, rs, bo in
                        [(2500, 600, 1.35), (2000, 500, 1.31), (1500, 400, 1.27),
                         (1000, 300, 1.23), (500, 200, 1.19), (0, 0, 1.05)]))
COMPOSITION = "GAS COMPOSITION mol percent\n" + "\n".join(f"C{i} {i * 1.1:.2f}" for i in range(1, 12))
PAGES = [LETTERHEAD + "Dear Sir, the study is attached.",
         LETTERHEAD + DL_TABLE,
         LETTERHEAD + COMPOSITION,
         LETTERHEAD + "Figure 3 " + " ".join(str(i) for i in range(30)),  # numbers, no terms
         LETTERHEAD + "end"]


class Store:
    def __init__(self, png: Path) -> None:
        self.png = png

    def texts(self, report_id: str) -> list[str]:
        return PAGES

    def text(self, report_id: str, page: int) -> str:
        return PAGES[page - 1]

    def page_count(self, report_id: str) -> int:
        return len(PAGES)

    def image_path(self, report_id: str, page: int) -> Path:
        return self.png


@pytest.fixture
def toolbox(tmp_path: Path):
    png = tmp_path / "p.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n")

    def make(pages: list[list[dict]] | None = None) -> Toolbox:
        return Toolbox("R", Store(png), WorkingRecord("R"), chat_fn=FakeLLM([], pages))
    return make


# -- the index -------------------------------------------------------------------------


def test_index_finds_table_pages_and_drops_the_letterhead() -> None:
    pages = index_pages(PAGES)
    dl, comp, plot = pages[1], pages[2], pages[3]
    assert dl.heading.startswith("DIFFERENTIAL VAPORIZATION AT 200 F")  # no letterhead
    assert dl.table and "DL" in dl.terms and "Rs/GOR" in dl.terms and dl.has_targets
    assert comp.numbers >= TABLE_MIN_NUMBERS and comp.has_targets is False  # no PVT term
    assert plot.table and not plot.has_targets
    assert not pages[0].table


def test_page_index_tool_reports_status(toolbox) -> None:
    tb = toolbox()
    out = tb.call("page_index", {})
    assert [r["page"] for r in out["table_pages"]] == [2] and out["todo"] == [2]
    assert out["table_pages"][0]["status"] == "todo"
    assert "[1, 3, 4, 5]" in out["other_pages"]


# -- coverage before submit --------------------------------------------------------------


def test_submit_needs_every_table_page_extracted_or_skipped(toolbox) -> None:
    tb = toolbox(pages=[[value("reservoir_temperature", 200, "°F", "UNKNOWN", 1)]])
    tb.call("extract_from_page", {"page": 1})
    tb.call("add_values", {"page": 1, "reason": "summary"})
    tb.call("run_checks", {})
    refused = tb.call("submit", {})
    assert "[2]" in refused["error"] and "skip_page" in refused["error"]
    assert "error" in tb.call("skip_page", {"page": 2, "reason": " "})
    assert tb.call("skip_page", {"page": 2, "reason": "checked: duplicate of p.1"})["todo"] == []
    assert tb.call("page_index", {"only_todo": True})["table_pages"] == []
    assert tb.call("submit", {})["submitted"] is True


# -- re-extraction and duplicates ---------------------------------------------------------


def test_reextraction_replaces_candidates_not_yet_added(toolbox) -> None:
    tb = toolbox(pages=[dl_page(), dl_page()])
    first = tb.call("extract_from_page", {"page": 2})
    second = tb.call("extract_from_page", {"page": 2})
    assert len(first["candidates"]) == len(second["candidates"]) == 10
    assert "10 pending candidates of an earlier reading" in second["replaced"]
    added = tb.call("add_values", {"page": 2, "reason": "DL"})
    assert len(added["added"]) == 10 and set(added["added"]) == {f"c{i}" for i in range(11, 21)}


def test_adding_a_value_again_is_skipped_as_a_duplicate(toolbox) -> None:
    tb = toolbox(pages=[dl_page(), dl_page(shift_at=1000)])
    tb.call("extract_from_page", {"page": 2})
    tb.call("add_values", {"page": 2, "reason": "DL"})
    tb.call("extract_from_page", {"page": 2})
    out = tb.call("add_values", {"page": 2, "reason": "again"})
    # 9 of 10 repeat a record value; Rs 3000 at 1000 psig differs, so it is added
    # (and R9 / R7 will question it), not silently dropped.
    assert len(out["duplicates_skipped"]) == 9 and len(out["added"]) == 1
    assert len(tb.record) == 11


def test_two_equal_values_in_one_row_survive_a_second_reading(toolbox) -> None:
    # A separator stock-tank row printing GOR 197 per separator barrel and 197 per STB.
    row = [value("solution_gor", 197, None, "SEPARATOR", 2, 0, "per separator barrel"),
           value("solution_gor", 197, None, "SEPARATOR", 2, 0, "per stock-tank barrel")]
    tb = toolbox(pages=[row, row])
    tb.call("extract_from_page", {"page": 2})
    assert len(tb.call("add_values", {"page": 2, "reason": "sep"})["added"]) == 2
    tb.call("extract_from_page", {"page": 2})
    out = tb.call("add_values", {"page": 2, "reason": "again"})
    assert out["added"] == {} and len(out["duplicates_skipped"]) == 2 and len(tb.record) == 2


def test_dl_relative_volume_is_rejected(toolbox) -> None:
    rows = dl_page() + [value("relative_volume", 1.8, None, "DL", 2, 1000)]
    out = toolbox(pages=[rows]).call("extract_from_page", {"page": 2})
    assert len(out["candidates"]) == 10
    assert any("relative_volume is CCE only" in r for r in out["rejected"])


def test_page_index_result_is_compacted_to_the_current_todo(toolbox) -> None:
    tb = toolbox()
    result = tb.call("page_index", {})
    tb.skipped[2] = "composition"
    assert "todo now: none" in tb.summarize("page_index", {}, json.loads(json.dumps(result)))


def test_a_focused_partial_reading_keeps_the_other_candidates(toolbox) -> None:
    rs_only = [v for v in dl_page() if v["property"] == "solution_gor"]
    tb = toolbox(pages=[dl_page(), rs_only])
    tb.call("extract_from_page", {"page": 2})
    second = tb.call("extract_from_page", {"page": 2, "focus": "the Rs column"})
    assert "5 pending candidates" in second["replaced"]  # the 5 Rs values, read again
    assert second["still_pending"].startswith("5 earlier candidates")  # Bo stays
    assert len(tb.call("add_values", {"page": 2, "reason": "DL"})["added"]) == 10


def test_page_text_reads_are_capped_until_the_page_is_extracted(toolbox) -> None:
    tb = toolbox(pages=[dl_page()])
    assert "text" in tb.call("read_page_text", {"page": 2})
    assert "text" in tb.call("read_page_text", {"page": 2})
    refused = tb.call("read_page_text", {"page": 2})
    assert "DIFFERENTIAL VAPORIZATION" in refused["error"] and "skip_page(2" in refused["error"]
    tb.call("extract_from_page", {"page": 2})
    assert "text" in tb.call("read_page_text", {"page": 2})  # one more read after extraction
    assert "target" in tb.call("read_page_text", {"page": 2})["error"]
    tb.call("extract_from_page", {"page": 2, "focus": "Rs"})
    assert "error" in tb.call("read_page_text", {"page": 2})  # a reread doesn't reset it
    assert set(tb.pending_by_page()) == {2}


def test_a_cut_off_extraction_fails_and_may_be_retried_once(toolbox, tmp_path) -> None:
    calls = []

    def runaway(messages, model=None, **kw) -> llm.ChatResult:
        calls.append(kw)
        return llm.ChatResult(text="", tool_calls=[], model="m", finish_reason="length")
    tb = toolbox()
    tb.chat_fn = runaway
    first = tb.call("extract_from_page", {"page": 2})
    assert "retry this page once" in first["error"] and 2 not in tb.extractions
    assert calls[0]["max_tokens"] == MAX_EXTRACTOR_TOKENS
    assert "skip_page(2" in tb.call("extract_from_page", {"page": 2})["error"]
    assert "already failed 2 times" in tb.call("extract_from_page", {"page": 2})["error"]
    assert len(calls) == 2 and tb.todo_pages() == [2]  # a failed page is still to do


def test_an_llm_error_is_a_failed_extraction(toolbox) -> None:
    def rate_limited(messages, model=None, **kw) -> llm.ChatResult:
        raise llm.LLMError("m: gave up after 6 attempts: 429")
    tb = toolbox()
    tb.chat_fn = rate_limited
    assert "extractor call failed" in tb.call("extract_from_page", {"page": 2})["error"]


def test_listing_an_unchanged_record_again_is_short(toolbox) -> None:
    tb = toolbox(pages=[dl_page()])
    tb.call("extract_from_page", {"page": 2})
    tb.call("add_values", {"page": 2, "reason": "DL"})
    tb.step = 5
    assert tb.call("list_values", {"page": 2})["count"] == 10
    tb.step = 6
    assert "no changes since step 5" in tb.call("list_values", {"page": 2})["unchanged"]
    assert tb.call("list_values", {})["count"] == 10  # other arguments: a new listing
    tb.call("update_value", {"value_id": "v1", "changes": {"value": 601}, "reason": "x"})
    assert tb.call("list_values", {"page": 2})["count"] == 10  # the record changed
