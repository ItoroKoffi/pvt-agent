"""The two baselines with a scripted fake extractor: no network, no report data."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_agent import dl_page, value

from pvt_agent import llm
from pvt_agent.baselines import common, direct, rag
from pvt_agent.schema import ExtractionMethod

REPORT = "FAKE_REPORT"
PAGES = ["SUMMARY bubble point pressure 2500 psig reservoir temperature 200 F",
         "DIFFERENTIAL LIBERATION solution gas oil ratio relative oil volume " + "1 2 3 " * 10,
         "OIL VISCOSITY centipoise pressure"]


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
def store(tmp_path: Path, monkeypatch) -> Store:
    monkeypatch.setattr(common, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setenv("DEV_EXTRACTOR_MODEL", "fake/extractor")
    png = tmp_path / "p.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n")
    return Store(png)


def fake_chat(replies: list, seen: list):
    """llm.chat stand-in: records each request, returns the next reply
    (a list of value dicts, or a ChatResult as is)."""
    def chat(messages, model=None, **kw) -> llm.ChatResult:
        seen.append({"messages": messages, "model": model, **kw})
        reply = replies.pop(0)
        if isinstance(reply, llm.ChatResult):
            return reply
        return llm.ChatResult(text=json.dumps({"values": reply}), tool_calls=[], model=model,
                              finish_reason="stop", cost=0.001, prompt_tokens=100,
                              completion_tokens=50)
    return chat


def on_page(values: list[dict], page: int) -> list[dict]:
    return [v | {"page": page} for v in values]


def test_chunks_are_fixed_four_page_groups() -> None:
    assert direct.chunks(3) == [[1, 2, 3]]
    assert direct.chunks(9) == [[1, 2, 3, 4], [5, 6, 7, 8], [9]]


def test_multi_page_reply_keeps_each_value_on_its_page() -> None:
    items = on_page([value("solution_gor", 600, "scf/bbl", "DL", 2, 2500)], 2) + [
        value("reservoir_temperature", 200, "°F", "UNKNOWN", 1) | {"page": 99}]
    vals = common.parse_multi_page(json.dumps({"values": items}), REPORT, [1, 2],
                                   ExtractionMethod.OCR_TEXT)
    assert [v.provenance.page for v in vals] == [2, None]  # page 99 is not in the call: unknown
    assert {v.provenance.extraction_method for v in vals} == {ExtractionMethod.OCR_TEXT}


def test_image_positions_map_to_pdf_pages() -> None:
    items = [value("solution_gor", 600, "scf/bbl", "DL", 2, 2500) | {"image": 2, "page": 5},
             value("reservoir_temperature", 200, "°F", "UNKNOWN", 1) | {"image": 4}]
    vals = common.parse_multi_page(json.dumps({"values": items}), REPORT, [9, 12, 3],
                                   ExtractionMethod.VISION, by_image=True)
    # image 2 is p.12 whatever page number the scan prints; there is no image 4
    assert [v.provenance.page for v in vals] == [12, None]


def test_direct_sends_all_pages_in_one_text_call(store, monkeypatch) -> None:
    seen: list = []
    monkeypatch.setattr(llm, "chat", fake_chat([on_page(dl_page(), 2)], seen))
    values = direct.run_direct(REPORT, store)
    assert len(seen) == 1 and len(values) == 10
    prompt = seen[0]["messages"][0]["content"]
    assert isinstance(prompt, str)  # text only, no image
    assert all(f"=== PAGE {p} ===" in prompt for p in (1, 2, 3))
    assert seen[0]["model"] == "fake/extractor" and seen[0]["max_tokens"] == 40_000
    run_dir = next((common.RUNS_DIR).glob("direct-*"))
    summary = json.loads((run_dir / "summary.json").read_text())
    assert summary["calls"] == 1 and summary["cost_usd"] == 0.001 and summary["values"] == 10
    assert summary["chunk_pages"] == 4 and summary["no_valid_page"] == 0
    assert (run_dir / "record.json").exists()


def test_direct_merges_chunks_and_counts_values_without_a_page(store, monkeypatch) -> None:
    monkeypatch.setattr(store, "texts", lambda rid: PAGES * 2)  # 6 pages: chunks 1-4 and 5-6
    seen: list = []
    no_page = [value("reservoir_temperature", 200, "°F", "UNKNOWN", 1)]  # no "page" field
    monkeypatch.setattr(llm, "chat", fake_chat([on_page(dl_page(), 2), no_page], seen))
    values = direct.run_direct(REPORT, store)
    assert len(seen) == 2 and "=== PAGE 5 ===" in seen[1]["messages"][0]["content"]
    assert len(values) == 11 and values[-1].provenance.page is None
    summary = json.loads(next(common.RUNS_DIR.glob("direct-*/summary.json")).read_text())
    assert summary["chunks"] == 2 and summary["no_valid_page"] == 1
    assert summary["system"] == "direct (OCR text only)" and summary["truncated_chunks"] == 0


def test_direct_reports_cut_off_chunks_and_recall_on_completed_ones(store, monkeypatch) -> None:
    monkeypatch.setattr(store, "texts", lambda rid: PAGES * 2)  # chunks 1-4 and 5-6
    labels = store.png.parent / "labels.json"
    gold = common.parse_multi_page(json.dumps({"values": on_page(dl_page(), 2) + on_page(
        dl_page(), 6)}), REPORT, [2, 6], ExtractionMethod.VISION)
    common.ExtractionRecord(report_id=REPORT, created_by="t", values=gold).save(labels)
    monkeypatch.setattr(common, "final_path", lambda rid: labels)
    cut = llm.ChatResult(text="", tool_calls=[], model="m", finish_reason="length")
    monkeypatch.setattr(llm, "chat", fake_chat([on_page(dl_page(), 2), cut], []))
    direct.run_direct(REPORT, store)
    run_dir = next(common.RUNS_DIR.glob("direct-*"))
    summary = json.loads((run_dir / "summary.json").read_text())
    assert summary["truncated_chunks"] == 1 and summary["completed_chunks"] == 1
    s = json.loads((run_dir / "score.json").read_text())
    assert s["completeness"] == 0.5 and s["completed_chunks"]["completeness"] == 1.0
    assert s["completed_chunks"]["pages"] == [1, 2, 3, 4]


def test_a_cut_off_reply_gives_no_values_and_no_retry(store, monkeypatch) -> None:
    seen: list = []
    cut = llm.ChatResult(text="", tool_calls=[], model="m", finish_reason="length")
    monkeypatch.setattr(llm, "chat", fake_chat([cut], seen))
    assert direct.run_direct(REPORT, store) == [] and len(seen) == 1
    summary = json.loads(next(common.RUNS_DIR.glob("direct-*/summary.json")).read_text())
    assert summary["failed_calls"] == 1


def test_rag_merges_groups_and_drops_repeats(store, monkeypatch) -> None:
    monkeypatch.setattr(rag, "QUERIES", {"DL": "differential liberation", "again": "solution gas"})
    # Two groups retrieve the DL page and read the same 10 values; the
    # second call also repeats one number twice in one row (kept).
    twice = [value("solution_gor", 197, None, "SEPARATOR", 2, 0, "per sep bbl"),
             value("solution_gor", 197, None, "SEPARATOR", 2, 0, "per STB")]
    seen: list = []
    def on_image(values: list[dict]) -> list[dict]:
        return [v | {"image": 1} for v in values]  # the DL page is the first image of both calls
    monkeypatch.setattr(llm, "chat", fake_chat([on_image(dl_page()),
                                                on_image(dl_page() + twice)], seen))
    merged = rag.run_rag(REPORT, store)
    assert len(seen) == 2 and len(merged) == 12
    content = seen[0]["messages"][0]["content"]
    images = [i for i, part in enumerate(content) if part.get("type") == "image_url"]
    assert images and all(content[i - 1]["text"].startswith("Image ") for i in images)
    assert "Ignore any page number printed on the scans" in " ".join(content[0]["text"].split())
    summary = json.loads(next(common.RUNS_DIR.glob("rag-*/summary.json")).read_text())
    assert summary["retrieved_pages"]["DL"][0] == 2
