"""Retrieval: OCR-noise normalization (no data needed) and BM25 ranking on
the dev reports.

Expected pages come from the dev reports' table titles:
  6407/9-1 (Draugen):  p9 "DIFFERENTIAL VAPORISATION AT 149°F",
                       p8 "PRESSURE-VOLUME RELATIONS", p10 "VISCOSITY DATA",
                       p11 "SEPARATOR TESTS OF RESERVOIR FLUID SAMPLE"
  34/10-7 (Gullfaks):  p12 "DIFFERENTIAL DEPLETION AT 72.8 C" (p13-14 are
                       its gas/oil compositions), p20 "VISCOSITY OF
                       RESERVOIR FLUID", p22 "SEPARATOR TESTS"
"""

from __future__ import annotations

import pytest

from conftest import DRAUGEN, GULLFAKS
from pvt_agent.pages import PageStore
from pvt_agent.retrieval import Retriever, expand_query, make_snippet, tokenize
from pvt_agent.splits import SplitViolationError, ids_in

# -- normalization (pure functions) ----------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("L1L.8", ["111.8"]),  # l/L read as 1 inside a number
        ("O.724", ["0.724"]),  # O read as 0 before a decimal point
        ("1O0 l0l", ["100", "101"]),
        ("4.9797E-O3", ["4.9797e-03"]),  # exponent kept, O fixed
        ("oil Il oil2 o.k", ["oil", "il", "oil2", "o", "k"]),  # words untouched
        ("|0.5", ["0.5"]),  # table border is not a 1
        ("differ-\n  ential", ["differential"]),  # hyphenated line break
        ("Sm3/Sm3  CO2", ["sm3", "sm3", "co2"]),
    ],
)
def test_tokenize_fixes_ocr_noise(text: str, expected: list[str]) -> None:
    assert tokenize(text) == expected


def test_query_expansion_adds_old_test_names() -> None:
    q = expand_query("Differential Liberation data")
    assert "differential vaporisation" in q and "differential depletion" in q
    assert expand_query("reservoir temperature") == "reservoir temperature"


def test_snippet_centres_on_query_words() -> None:
    text = "filler " * 100 + "the DIFFERENTIAL VAPORISATION table" + " filler" * 100
    snip = make_snippet(text, {"differential", "vaporisation"}, width=60)
    assert "DIFFERENTIAL VAPORISATION" in snip and len(snip) <= 60


# -- ranking on dev reports ------------------------------------------------


@pytest.fixture
def retriever(store: PageStore) -> Retriever:
    return Retriever(store)


def top_pages(r: Retriever, report_id: str, query: str, k: int = 3) -> list[int]:
    return [h.page for h in r.search(report_id, query, k)]


@pytest.mark.data
@pytest.mark.parametrize(
    "report_id, query, page",
    [
        (DRAUGEN, "differential liberation", 9),
        (GULLFAKS, "differential liberation", 12),
        (DRAUGEN, "constant composition expansion", 8),
        (DRAUGEN, "viscosity", 10),
        (GULLFAKS, "viscosity", 20),
        (DRAUGEN, "separator test", 11),
        (GULLFAKS, "separator test", 22),
    ],
)
def test_table_page_in_top_3(retriever: Retriever, report_id: str, query: str, page: int) -> None:
    assert page in top_pages(retriever, report_id, query)


@pytest.mark.data
def test_dl_query_top_3_are_all_dl_pages_for_gullfaks(retriever: Retriever) -> None:
    assert set(top_pages(retriever, GULLFAKS, "differential liberation")) == {12, 13, 14}


@pytest.mark.data
def test_hits_are_sorted_one_based_with_snippets(retriever: Retriever) -> None:
    hits = retriever.search(DRAUGEN, "differential liberation", k=4)
    assert len(hits) == 4
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)
    assert all(1 <= h.page <= 16 and h.report_id == DRAUGEN for h in hits)
    assert all("differential" in h.snippet.lower() for h in hits)


@pytest.mark.data
def test_no_match_returns_nothing(retriever: Retriever) -> None:
    assert retriever.search(DRAUGEN, "zzzz qqqq", k=5) == []


@pytest.mark.data
def test_retriever_respects_split_guard(retriever: Retriever) -> None:
    with pytest.raises(SplitViolationError):
        retriever.search(ids_in("test")[0], "viscosity")


@pytest.mark.data
def test_embeddings_optional(store: PageStore) -> None:
    pytest.importorskip("sentence_transformers")
    r = Retriever(store, use_embeddings=True)
    assert 9 in top_pages(r, DRAUGEN, "differential liberation", k=5)
