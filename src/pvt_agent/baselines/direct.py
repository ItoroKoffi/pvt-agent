"""
Baseline 1: direct LLM extraction from the report's OCR text.

    python -m pvt_agent.baselines.direct --report 34/10-7 [--final]

The report's OCR text goes to the extractor in fixed chunks of
CHUNK_PAGES consecutive pages, each page marked "=== PAGE n ===", with the
agent's extraction prompt; the replies' values are merged and
deduplicated (common.merge). No page images, no retrieval, no tools, no
checks, no retries.

Why chunks. The first version sent the whole report in one call. Its
input fit easily (about 10k tokens on both dev reports), but the reply
did not: the extractor spent 26-30k of the 40k-token cap (the agent's,
kept the same here) on reasoning and was cut off while writing 126-158
values, so both dev runs returned nothing. A chunk of 4 pages is what
the agent's extractor does per page, times four. The size was fixed once
at 4 and is not tuned (docs/findings.md).

Values are recorded with extraction_method "ocr_text": the model saw only
the text layer.

Output: runs/direct-<timestamp>/record.json, summary.json (calls, tokens,
cost) and score.json when the report has final labels.
"""

from __future__ import annotations

from pvt_agent.agent.prompts import EXTRACTION_PROMPT
from pvt_agent.baselines.common import MULTI_PAGE_NOTE, BaselineRun, CallLog, cli, extract, merge
from pvt_agent.schema import ExtractionMethod, PVTValue

CHUNK_PAGES = 4  # pages per call; fixed, see the module docstring

TEXT_ONLY_NOTE = """\
There is no page image in this request: the OCR text below is all you
have. Transcribe from it, keeping its numbers as they are.
"""


def chunks(n_pages: int, size: int = CHUNK_PAGES) -> list[list[int]]:
    """Consecutive 1-based page groups of `size` pages (the last may be shorter)."""
    return [list(range(start, min(start + size, n_pages + 1)))
            for start in range(1, n_pages + 1, size)]


def run_direct(report_id: str, store) -> list[PVTValue]:
    """Extract every value of a report from its OCR text; see the module docstring."""
    run = BaselineRun("direct", report_id)
    texts = store.texts(report_id)
    log = CallLog()
    values: list[PVTValue] = []
    groups = chunks(len(texts))
    dropped = 0
    for pages in groups:
        body = "\n".join(f"=== PAGE {p} ===\n{texts[p - 1]}" for p in pages)
        prompt = f"{EXTRACTION_PROMPT}\n{MULTI_PAGE_NOTE}\n{TEXT_ONLY_NOTE}\n{body}"
        dropped += merge(values, extract([{"role": "user", "content": prompt}], report_id, pages,
                                         ExtractionMethod.OCR_TEXT, log))
    run.finish(values, log, {"chunks": len(groups), "chunk_pages": CHUNK_PAGES,
                             "duplicates_dropped": dropped})
    return values


def main() -> None:
    report_id, store = cli("direct", "Direct LLM extraction baseline (OCR text, 4-page chunks).")
    run_direct(report_id, store)


if __name__ == "__main__":
    main()
