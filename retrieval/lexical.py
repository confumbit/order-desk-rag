"""In-memory lexical ranking and reciprocal rank fusion for reviewed text."""

import math
import unicodedata

from rank_bm25 import BM25Okapi


# Keep negation and medicine-related terms, including "no" and "not".
_STOPWORDS = frozenset(
    "a an the is are was were be been being do does did can could would should "
    "will what which who whom whose when where why how of for to in on at "
    "from by with and or this that these those it its i we you they he she "
    "me us my our your their".split()
)
_DASHES = str.maketrans({"‐": "-", "‑": "-", "–": "-", "−": "-"})
_UNITS = frozenset({"mg", "mcg", "μg", "g", "kg", "ml", "l", "iu"})


def tokenize(text: str) -> list[str]:
    """Normalize text while retaining Unicode marks and numeric strengths."""
    text = unicodedata.normalize("NFKC", text).casefold().translate(_DASHES)
    tokens: list[str] = []
    current: list[str] = []

    def flush() -> None:
        if not current:
            return
        token = "".join(current)
        current.clear()
        # A hyphenated name can also match its individual components.
        for part in dict.fromkeys([token, *token.split("-")]):
            if part and part not in _STOPWORDS:
                tokens.append(part)

    for i, char in enumerate(text):
        category = unicodedata.category(char)
        if category[0] in "LNM":
            current.append(char)
        elif (
            char == "." and current and current[-1].isdigit()
            and i + 1 < len(text) and text[i + 1].isdigit()
        ):
            current.append(char)
        elif (
            char == "-" and current and current[-1] != "-"
            and i + 1 < len(text) and unicodedata.category(text[i + 1])[0] in "LN"
        ):
            current.append(char)
        else:
            flush()
    flush()
    # Canonicalize spaced strengths without matching unrelated strengths on units alone.
    combined: list[str] = []
    for token in tokens:
        if token in _UNITS and combined and combined[-1].replace(".", "", 1).isdigit():
            combined[-1] += token
        else:
            combined.append(token)
    return combined


class LexicalIndex:
    """Index chunk ID to reviewed text. Eligibility is applied before ranking."""

    def __init__(self, texts: dict[str, str]) -> None:
        self._ids = sorted(texts)
        corpus = [tokenize(texts[chunk_id]) for chunk_id in self._ids]
        # BM25Okapi requires a nonempty corpus with a nonzero average length.
        self._index = BM25Okapi(corpus) if any(corpus) else None

    def rank(self, query: str, eligible: set[str]) -> list[str]:
        terms = tokenize(query)
        if self._index is None or not terms or not eligible:
            return []
        scores = self._index.get_scores(terms)
        matches = [
            (chunk_id, float(score))
            for chunk_id, score in zip(self._ids, scores)
            if chunk_id in eligible and score > 0
        ]
        return [chunk_id for chunk_id, _ in sorted(matches, key=lambda x: (-x[1], x[0]))]


def rrf(dense: list[str], lexical: list[str], k: int = 60) -> list[str]:
    """Fuse unique rankings with equal weights and prefer dense ranks on ties."""
    if k < 0:
        raise ValueError("k must be nonnegative")

    def ranks(items: list[str]) -> dict[str, int]:
        return {item: i for i, item in enumerate(dict.fromkeys(items), start=1)}

    dense_rank = ranks(dense)
    lexical_rank = ranks(lexical)
    ids = dense_rank.keys() | lexical_rank.keys()

    def sort_key(item: str) -> tuple[float, float, float, str]:
        score = sum(
            1 / (k + ranks_[item])
            for ranks_ in (dense_rank, lexical_rank)
            if item in ranks_
        )
        return (
            -score,
            dense_rank.get(item, math.inf),
            lexical_rank.get(item, math.inf),
            item,
        )

    return sorted(ids, key=sort_key)
