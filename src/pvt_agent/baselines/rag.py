"""
Baseline 2: conventional RAG over the report's pages.

    python -m pvt_agent.baselines.rag --report 34/10-7 [--final]

For each property group in QUERIES, BM25 (retrieval.Retriever, the same
index the agent's search_report uses) retrieves the top K pages. Those
page images, each with its OCR text, go to the extractor in one call with
the agent's extraction prompt. The groups' values are merged and
deduplicated. No checks, no retries, no second retrieval.

Deduplication: a page retrieved for two groups is read twice, so a value
from a later group is dropped when an earlier group already gave the same
property, test type, page, row pressure and number (agent.tools.same_value,
the key add_values uses). Equal values within one call are kept: one row
may print the same number twice (two GOR bases).

The queries name each group in the words the dev reports and the older
test names use (CLAUDE.md); they were written once and not tuned for score.

Output: runs/rag-<timestamp>/record.json, summary.json (retrieved pages,
calls, tokens, cost) and score.json when the report has final labels.
"""

from __future__ import annotations

from pvt_agent import llm
from pvt_agent.agent.prompts import EXTRACTION_PROMPT, OCR_HINT
from pvt_agent.agent.tools import OCR_HINT_CHARS, same_value
from pvt_agent.baselines.common import MULTI_PAGE_NOTE, BaselineRun, CallLog, cli, extract
from pvt_agent.retrieval import Retriever
from pvt_agent.schema import ExtractionMethod, PVTValue

K = 3  # pages per property group

# Property group -> BM25 query.
QUERIES: dict[str, str] = {
    "summary, bubble point and reservoir conditions":
        "summary bubble point pressure saturation pressure reservoir temperature "
        "reservoir pressure bottom hole",
    "CCE: relative volume and compressibility":
        "constant composition expansion pressure volume relations relative volume compressibility",
    "DL: Rs, Bo, density, Bg, Z":
        "differential liberation solution gas oil ratio relative oil volume formation volume "
        "factor density gas deviation factor",
    "separator and flash tests":
        "separator test flash stock tank gas oil ratio gravity formation volume factor",
    "viscosity": "oil viscosity centipoise pressure",
}


def run_rag(report_id: str, store) -> list[PVTValue]:
    """Retrieve, read and merge; see the module docstring."""
    run = BaselineRun("rag", report_id)
    retriever = Retriever(store)
    log = CallLog()
    merged: list[PVTValue] = []
    retrieved: dict[str, list[int]] = {}
    for group, query in QUERIES.items():
        pages = [h.page for h in retriever.search(report_id, query, k=K)]
        retrieved[group] = pages
        if not pages:
            continue
        content: list[dict] = [{"type": "text", "text": f"{EXTRACTION_PROMPT}\n{MULTI_PAGE_NOTE}"}]
        for p in pages:
            ocr = OCR_HINT.format(ocr=store.text(report_id, p)[:OCR_HINT_CHARS])
            content += [{"type": "text", "text": f"=== PAGE {p} ===\n{ocr}"},
                        llm.image_part(store.image_path(report_id, p))]
        values = extract([{"role": "user", "content": content}], report_id, pages,
                         ExtractionMethod.VISION, log)
        earlier = list(merged)
        for v in values:
            match = next((m for m in earlier if same_value(v, m)), None)
            if match is None:
                merged.append(v)
            else:
                earlier.remove(match)  # each earlier value absorbs one repeat
    run.finish(merged, log, {"k": K, "retrieved_pages": retrieved})
    return merged


def main() -> None:
    report_id, store = cli("rag", "Conventional RAG baseline (BM25 top-k pages, one call per group).")
    run_rag(report_id, store)


if __name__ == "__main__":
    main()
