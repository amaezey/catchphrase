"""Score recurring passages and preserve their positions in the input text."""

import re
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from time import monotonic
from typing import TypedDict

import numpy as np
from numpy.typing import NDArray

from .text import SENTENCE_BREAK

DEFAULT_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
WORD = re.compile(r"\S+")


class Occurrence(TypedDict):
    unit: int
    start: int
    end: int


class Passage(TypedDict):
    id: int
    text: str
    occurrences: list[Occurrence]


class Pair(TypedDict):
    left: int
    right: int
    score: float


def windows(
    text: str, start: int, end: int, width: int, stride: int
) -> Iterator[tuple[int, int]]:
    words = list(WORD.finditer(text, start, end))
    for first in range(0, len(words), stride):
        stop = min(first + width, len(words))
        yield words[first].start(), words[stop - 1].end()
        if stop == len(words):
            return


def prepare_passages(
    texts: list[str], *, window_words: int, overlap_words: int
) -> list[Passage]:
    """Index sentence and record windows by text with every unique source span."""
    if window_words < 1 or not 0 <= overlap_words < window_words:
        raise ValueError(
            "Passage overlap must be nonnegative and smaller than the window."
        )
    stride = window_words - overlap_words

    def spans_for(text: str) -> set[tuple[int, int]]:
        spans = set(windows(text, 0, len(text), window_words, stride))
        for start, end in sentence_spans(text, SENTENCE_BREAK):
            spans.update(windows(text, start, end, window_words, stride))
        return spans

    return index_passages(texts, spans_for)


def sentence_spans(text: str, boundary: re.Pattern[str]) -> Iterator[tuple[int, int]]:
    start = 0
    for match in boundary.finditer(text):
        yield start, match.start()
        start = match.end()
    yield start, len(text)


def index_passages(
    texts: list[str], spans_for: Callable[[str], Iterable[tuple[int, int]]]
) -> list[Passage]:
    """Index each surface once while retaining its source spans."""
    by_text: dict[str, Passage] = {}
    for unit, text in enumerate(texts):
        for start, end in sorted(set(spans_for(text))):
            surface = " ".join(text[start:end].split())
            if surface not in by_text:
                by_text[surface] = {
                    "id": len(by_text),
                    "text": surface,
                    "occurrences": [],
                }
            by_text[surface]["occurrences"].append(
                {"unit": unit, "start": start, "end": end}
            )
    return list(by_text.values())


def embed_passages(
    passages: list[Passage],
    *,
    model: str,
    model_cache: Path | None,
    local_files_only: bool,
    model_path: Path | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> NDArray[np.float32]:
    """Embed passages locally, optionally using an exact model snapshot."""
    if not passages:
        return np.empty((0, 0), dtype=np.float32)
    from fastembed import TextEmbedding

    embedder = TextEmbedding(
        model_name=model,
        cache_dir=str(model_cache) if model_cache is not None else None,
        local_files_only=local_files_only,
        specific_model_path=str(model_path) if model_path is not None else None,
    )
    vectors = embedder.embed(passage["text"] for passage in passages)
    if progress is None:
        return np.asarray(list(vectors), dtype=np.float32)

    total = len(passages)
    progress(0, total)
    embeddings = []
    next_update = monotonic() + 1
    for completed, vector in enumerate(vectors, 1):
        embeddings.append(vector)
        now = monotonic()
        if completed == total or now >= next_update:
            progress(completed, total)
            next_update = now + 1
    return np.asarray(embeddings, dtype=np.float32)


def source_range(passage: Passage) -> tuple[int | None, int, int]:
    """Summarize the positions needed to check independent occurrences."""
    occurrences = passage["occurrences"]
    unit = occurrences[0]["unit"]
    if any(item["unit"] != unit for item in occurrences):
        return None, 0, 0
    return (
        unit,
        min(item["end"] for item in occurrences),
        max(item["start"] for item in occurrences),
    )


def independent(
    left: tuple[int | None, int, int], right: tuple[int | None, int, int]
) -> bool:
    left_unit, left_end, left_start = left
    right_unit, right_end, right_start = right
    return (
        left_unit is None
        or right_unit is None
        or left_unit != right_unit
        or left_end <= right_start
        or right_end <= left_start
    )


def iter_pairs(
    passages: list[Passage],
    embeddings: NDArray[np.float32],
    *,
    threshold: float,
    batch_size: int = 128,
) -> Iterator[Pair]:
    """Yield every qualifying pair, including exact repeats represented by self-pairs."""
    if not -1 <= threshold <= 1 or batch_size < 1:
        raise ValueError(
            "Similarity must be between -1 and 1 and batch size must be positive."
        )
    if embeddings.ndim != 2 or embeddings.shape[0] != len(passages):
        raise ValueError("Expected one embedding per passage.")
    if not passages:
        return
    norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
    if np.any(norms == 0) or not np.all(np.isfinite(norms)):
        raise ValueError("The embedding model returned a zero or non-finite vector.")
    vectors = embeddings / norms
    ranges = [source_range(passage) for passage in passages]
    count = len(passages)
    for left_start in range(0, count, batch_size):
        left_block = vectors[left_start : left_start + batch_size]
        for right_start in range(left_start, count, batch_size):
            right_block = vectors[right_start : right_start + batch_size]
            scores = left_block @ right_block.T
            np.clip(scores, -1, 1, out=scores)
            if left_start == right_start:
                np.fill_diagonal(scores, 1)
                scores[np.tril_indices(len(scores), k=-1)] = -np.inf
            for left_local, right_local in np.argwhere(scores >= threshold):
                left = left_start + left_local
                right = right_start + right_local
                if independent(ranges[left], ranges[right]):
                    yield {
                        "left": passages[left]["id"],
                        "right": passages[right]["id"],
                        "score": float(scores[left_local, right_local]),
                    }
