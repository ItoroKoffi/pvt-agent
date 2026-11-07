"""
Baseline 1: direct LLM extraction from the report's OCR text.

    python -m pvt_agent.baselines.direct --report 34/10-7 [--final]

The OCR text of every page, each marked "=== PAGE n ===", goes to the
extractor in one call with the agent's extraction prompt; the reply's
values are the record. No page images, no retrieval, no tools, no checks,
no retries. The report is split into page chunks only when its text is
longer than MAX_CHARS, so that prompt plus reply fit the model's context.

Values are recorded with extraction_method "ocr_text": the model saw only
the text layer.

Output: runs/direct-<timestamp>/record.json, summary.json (calls, tokens,
cost) and score.json when the report has final labels.
"""

from __future__ import annotations

from pvt_agent.agent.prompts import EXTRACTION_PROMPT
from pvt_agent.baselines.common import MULTI_PAGE_NOTE, BaselineRun, CallLog, cli, extract
from pvt_agent.schema import ExtractionMethod, PVTValue

# Characters of OCR text per call. Noisy OCR runs at roughly 3-4
# characters per token, so 200k characters is about 60k tokens: with the
# prompt and the 40k-token reply cap that stays inside a 128k context.
# The dev reports (22 and 16 pages) fit in one call.
MAX_CHARS = 200_000

TEXT_ONLY_NOTE = """\
There is no page image in this request: the OCR text below is all you
have. Transcribe from it, keeping its numbers as they are.
"""


def chunks(texts: list[str], max_chars: int = MAX_CHARS) -> list[list[int]]:
    """Consecutive 1-based page groups whose marked text fits max_chars.
    A page longer than max_chars on its own is a chunk by itself."""
    out: list[list[int]] = [[]]
    size = 0
    for page, text in enumerate(texts, start=1):
        n = len(text) + 20  # the page marker
        if out[-1] and size + n > max_chars:
            out.append([])
            size = 0
        out[-1].append(page)
        size += n
    return out


def run_direct(report_id: str, store) -> list[PVTValue]:
    """Extract every value of a report from its OCR text; see the module docstring."""
    run = BaselineRun("direct", report_id)
    texts = store.texts(report_id)
    log = CallLog()
    values: list[PVTValue] = []
    groups = chunks(texts)
    for pages in groups:
        body = "\n".join(f"=== PAGE {p} ===\n{texts[p - 1]}" for p in pages)
        prompt = f"{EXTRACTION_PROMPT}\n{MULTI_PAGE_NOTE}\n{TEXT_ONLY_NOTE}\n{body}"
        values += extract([{"role": "user", "content": prompt}], report_id, pages,
                          ExtractionMethod.OCR_TEXT, log)
    run.finish(values, log, {"chunks": len(groups), "max_chars": MAX_CHARS})
    return values


def main() -> None:
    report_id, store = cli("direct", "Direct LLM extraction baseline (OCR text, one call).")
    run_direct(report_id, store)


if __name__ == "__main__":
    main()
