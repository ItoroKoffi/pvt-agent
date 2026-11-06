"""
Page-level retrieval within one report.

`Retriever.search(report_id, query, k)` returns the k best pages of a report
for a query, with scores and a short snippet. Each page is one document.

Main retriever: BM25 (rank_bm25.BM25Okapi) over the OCR text, after light
normalization for OCR noise:
  - lowercase; words broken across lines by a hyphen are rejoined
    ("differ-\\nential" -> "differential");
  - inside number-like tokens, letters OCR commonly confuses with digits are
    mapped back: o -> 0 and l, i, | -> 1 ("L1L.8" -> "111.8",
    "4.9797E-O3" -> "4.9797e-03"). A token counts as number-like only if it
    already has a real digit, so "oil" stays "oil";
  - queries are expanded with the names older reports use for the same
    test (TEST_SYNONYMS): a 1984 Core Lab report says "differential
    vaporisation", a Statoil one says "differential depletion", and neither
    says "liberation".

Optional second retriever (use_embeddings=True): sentence-transformers
embeddings of each page, fused with BM25 by reciprocal rank fusion. Needs
`pip install -e ".[embeddings]"` (PyTorch); BM25 alone needs nothing extra.

The retriever reads pages through PageStore, so the dev/test guard applies.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from rank_bm25 import BM25Okapi

from pvt_agent.pages import PageStore

if TYPE_CHECKING:  # only for type hints; the import is optional
    import numpy as np

# ---------------------------------------------------------------------------
# Normalization
# ---------------------------------------------------------------------------

# Letters OCR returns in place of digits, and the fix. "|" is deliberately
# not mapped to 1: in OCR'd tables it is usually a column border.
_DIGIT_LOOKALIKES = str.maketrans({"o": "0", "l": "1", "i": "1"})
_D = r"[0-9oli]"  # a digit or a look-alike
# Tokens, tried in order:
#  1. number-like: at most one look-alike, then a real digit, then digits or
#     look-alikes, optional decimal parts and exponent ("l1l.8",
#     "4.9797e-o3", "3,50"); or a single look-alike before a decimal point
#     followed by a real digit ("o.724"). Requiring a real digit early keeps
#     words such as "oil2" or "o.k" from being read as numbers;
#  2. any other run of letters and digits ("oil", "sm3", "co2").
_NUMBER = (
    rf"(?:{_D}?[0-9]{_D}*|[oli](?=[.,][0-9]))"
    rf"(?:[.,]{_D}+)*(?:e[-+]?{_D}+)?"
)
_TOKEN = re.compile(rf"{_NUMBER}(?![a-z])|[a-z0-9]+")


def _is_number_like(token: str) -> bool:
    return re.fullmatch(_NUMBER, token) is not None


def normalize_text(text: str) -> str:
    """Lowercase, rejoin hyphenated line breaks, collapse whitespace."""
    text = text.lower()
    text = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text)  # "differ-\nential"
    return re.sub(r"\s+", " ", text).strip()


def _fix_number(token: str) -> str:
    """Map OCR look-alike letters to digits in a number-like token.

    Tokens without any real digit (words like "oil", "ii") are left alone.
    """
    if _is_number_like(token):
        # The exponent marker "e" is not a look-alike, so it survives.
        return token.translate(_DIGIT_LOOKALIKES)
    return token


def tokenize(text: str) -> list[str]:
    """Normalized tokens of a page or query."""
    return [_fix_number(t) for t in _TOKEN.findall(normalize_text(text))]


# Heading weight: the first HEADING_LINES non-blank lines of a page are
# counted HEADING_EXTRA more times. Lab reports put the table title there
# ("DIFFERENTIAL VAPORISATION AT 149°F"), while contents and summary pages
# repeat the same words in running text and would otherwise outrank the
# table itself. Chosen on the two dev reports (7 queries): every target
# table page moved into the top 3. Provisional; recheck when labels exist.
HEADING_LINES = 10
HEADING_EXTRA = 2


def page_tokens(text: str) -> list[str]:
    """Tokens of one page for the BM25 index, with the heading weighted."""
    lines = [l for l in text.splitlines() if len(l.strip()) > 2]
    heading = tokenize("\n".join(lines[:HEADING_LINES]))
    return tokenize(text) + heading * HEADING_EXTRA


# Query expansion: each key phrase, if present in the query, adds the
# phrases that older reports use for the same test. Built from the DEV
# reports only (see CLAUDE.md): Core Lab 1984 (6407/9-1) and Statoil
# (34/10-7) wording, plus the CCE / flash equivalents from the triage.
TEST_SYNONYMS: dict[str, list[str]] = {
    "differential liberation": [
        "differential vaporisation", "differential vaporization",
        "differential depletion", "differentially liberated",
    ],
    "constant composition expansion": [
        "constant mass expansion", "pressure-volume relations", "relative volume",
    ],
    "constant mass expansion": [
        "constant composition expansion", "pressure-volume relations", "relative volume",
    ],
    "separator test": ["flash separation", "separator tests"],
    "bubble point": ["saturation pressure"],
    "solution gas-oil ratio": ["solution gas/oil ratio", "gas-oil ratio"],
    "formation volume factor": ["relative oil volume", "form vol fact"],
}


def expand_query(query: str) -> str:
    """The query plus synonyms for any test names it contains."""
    q = normalize_text(query)
    extra = [s for phrase, syns in TEST_SYNONYMS.items() if phrase in q for s in syns]
    return " ".join([q, *extra])


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Hit:
    """One retrieved page."""

    report_id: str
    page: int  # 1-based
    score: float
    snippet: str


def make_snippet(text: str, query_tokens: set[str], width: int = 240) -> str:
    """The `width`-character window of the page with the most query words.

    Gives the agent (and a human reviewer) a quick look at why the page
    matched, without the whole page.
    """
    flat = re.sub(r"\s+", " ", text).strip()
    if len(flat) <= width:
        return flat
    words = flat.split(" ")
    starts, pos = [], 0
    for w in words:  # character offset of every word
        starts.append(pos)
        pos += len(w) + 1
    best_start, best_hits = 0, -1
    for i, start in enumerate(starts):
        window = flat[start:start + width]
        hits = sum(1 for t in tokenize(window) if t in query_tokens)
        if hits > best_hits:
            best_start, best_hits = start, hits
    return flat[best_start:best_start + width].strip()


# ---------------------------------------------------------------------------
# Retrievers
# ---------------------------------------------------------------------------


class Retriever:
    """Page search within one report.

    Args:
        store: where page text comes from (applies the dev/test guard).
        use_embeddings: also rank by embedding similarity and fuse with BM25.
        embedding_model: sentence-transformers model name, if used.
        expand: add TEST_SYNONYMS to queries (on by default).
    """

    def __init__(
        self,
        store: PageStore,
        use_embeddings: bool = False,
        embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2",
        expand: bool = True,
    ) -> None:
        self.store = store
        self.expand = expand
        self.use_embeddings = use_embeddings
        self._bm25: dict[str, BM25Okapi] = {}
        self._embeddings: dict[str, np.ndarray] = {}
        self._encoder = None
        if use_embeddings:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise ImportError(
                    'use_embeddings=True needs: pip install -e ".[embeddings]"'
                ) from exc
            self._encoder = SentenceTransformer(embedding_model)

    def search(self, report_id: str, query: str, k: int = 5) -> list[Hit]:
        """Top-k pages of a report for a query, best first.

        Pages with no matching word at all are not returned, so fewer than
        k hits can come back.
        """
        texts = self.store.texts(report_id)
        q = expand_query(query) if self.expand else query
        q_tokens = tokenize(q)

        scores = self._bm25_index(report_id).get_scores(q_tokens)
        ranking = sorted(range(len(texts)), key=lambda i: -scores[i])
        ranking = [i for i in ranking if scores[i] > 0]
        if self.use_embeddings:
            ranking, scores = self._fuse_with_embeddings(report_id, q, ranking)

        qset = set(q_tokens)
        return [
            Hit(report_id, i + 1, float(scores[i]), make_snippet(texts[i], qset))
            for i in ranking[:k]
        ]

    # -- internals --------------------------------------------------------

    def _bm25_index(self, report_id: str) -> BM25Okapi:
        """BM25 over the report's pages, built once per report."""
        if report_id not in self._bm25:
            # A blank page still needs a token: BM25Okapi divides by length.
            docs = [page_tokens(t) or ["<empty>"] for t in self.store.texts(report_id)]
            self._bm25[report_id] = BM25Okapi(docs)
        return self._bm25[report_id]

    def _fuse_with_embeddings(
        self, report_id: str, query: str, bm25_ranking: list[int]
    ) -> tuple[list[int], dict[int, float]]:
        """Reciprocal rank fusion of BM25 and embedding rankings.

        RRF score = sum over rankers of 1 / (60 + rank). It needs no score
        calibration between the two rankers, which is why it is used here.
        """
        import numpy as np

        if report_id not in self._embeddings:
            pages = [normalize_text(t) for t in self.store.texts(report_id)]
            self._embeddings[report_id] = self._encoder.encode(
                pages, normalize_embeddings=True)
        q_vec = self._encoder.encode([normalize_text(query)], normalize_embeddings=True)[0]
        sims = self._embeddings[report_id] @ q_vec
        emb_ranking = list(np.argsort(-sims))

        fused: dict[int, float] = {}
        for ranking in (bm25_ranking, emb_ranking):
            for rank, i in enumerate(ranking):
                fused[int(i)] = fused.get(int(i), 0.0) + 1.0 / (60 + rank + 1)
        order = sorted(fused, key=lambda i: -fused[i])
        return order, fused
