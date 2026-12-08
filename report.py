"""Turn occurrence-level analysis into one browsable report."""

import math
import re
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from itertools import accumulate, islice
from pathlib import Path

from families import group_families
from lexical import Position, Token, index_tokens, iter_spans
from recurring_text import DEFAULT_MODEL, segment
from semantic import WORD, embed_passages, iter_pairs, prepare_passages
from transcript_import import inspect_source

EXAMPLE_LIMIT = 12
CONTEXT_CHARS = 100
SOURCE_CONTEXT_CHARS = 1200
SIMILARITY_THRESHOLD = 0.70
PHRASE_MIN_OCCURRENCES = 2
STEMMING_LANGUAGE = "english"
TYPO_EDITS = 1
PASSAGE_WORDS = 64
PASSAGE_OVERLAP_WORDS = 18


@dataclass(frozen=True)
class Record:
    text: str
    source: int
    record_index: int
    name: str
    row: int | None
    newlines: tuple[int, ...]
    numbering: str | None

    def location(self, offset: int) -> str:
        if self.row is not None:
            position = "message" if self.numbering == "message" else "record on line"
            return f"{self.name} · {position} {self.row:,}"
        line = 1 + bisect_right(self.newlines, offset)
        return f"{self.name} · line {line:,}"


def import_records(entry):
    imported = inspect_source(entry)
    if imported["status"] != "ready":
        raise ValueError(f"{entry['name']}: {imported['message']}")
    return imported


def make_record(entry, source, record_index, row, text, numbering):
    newlines = tuple(match.start() for match in re.finditer("\n", text))
    return Record(text, source, record_index, entry["name"], row, newlines, numbering)


def read_sources(sources):
    records = []
    for source, entry in enumerate(sources):
        imported = import_records(entry)
        for record_index, (row, body) in enumerate(imported["records"]):
            if body.strip():
                records.append(
                    make_record(
                        entry,
                        source,
                        record_index,
                        row,
                        body,
                        imported.get("numbering"),
                    )
                )
    return records


def non_overlapping(positions: list[Position], width: int) -> list[Position]:
    result = []
    unit, next_start = -1, 0
    for position in positions:
        sentence, start = position
        if sentence != unit or start >= next_start:
            result.append(position)
            unit, next_start = sentence, start + width
    return result


def quote(records, ref):
    record = records[ref["unit"]]
    return " ".join(record.text[ref["start"] : ref["end"]].split())


def excerpt(record, start, end, context):
    left = max(0, start - context)
    right = min(len(record.text), end + context)
    return {
        "label": record.location(start),
        "before": ("…" if left else "") + record.text[left:start],
        "match": record.text[start:end],
        "after": record.text[end:right] + ("…" if right < len(record.text) else ""),
    }


def example(records, ref):
    record = records[ref["unit"]]
    start, end = ref["start"], ref["end"]
    return excerpt(record, start, end, CONTEXT_CHARS) | {
        "source_id": record.source,
        "record_index": record.record_index,
        "start": start,
        "end": end,
    }


def source_excerpt(entry, reference):
    """Read the cited record from the submitted input with more surrounding text."""
    fields = ("record_index", "start", "end")
    if not isinstance(reference, dict) or any(
        type(reference.get(field)) is not int for field in fields
    ):
        raise ValueError("Choose a valid source location.")
    record_index, start, end = (reference[field] for field in fields)
    if record_index < 0 or not 0 <= start < end:
        raise ValueError("Choose a valid source location.")
    imported = import_records(entry)
    if record_index >= len(imported["records"]):
        raise ValueError("Couldn’t find the cited record in this input.")
    row, text = imported["records"][record_index]
    if end > len(text):
        raise ValueError("Couldn’t find the cited text in this record.")
    record = make_record(entry, 0, record_index, row, text, imported.get("numbering"))
    return excerpt(record, start, end, SOURCE_CONTEXT_CHARS)


def best_examples(records, refs):
    # Show one of each wording first, then widen the sample across sources.
    first_wordings, first_sources = {}, {}
    for index, ref in enumerate(refs):
        first_wordings.setdefault(quote(records, ref), index)
        first_sources.setdefault(records[ref["unit"]].source, index)
    indices = dict.fromkeys((*first_wordings.values(), *first_sources.values()))
    chosen = list(indices)[:EXAMPLE_LIMIT]
    if len(chosen) < EXAMPLE_LIMIT:
        remainder = (i for i in range(len(refs)) if i not in indices)
        chosen.extend(islice(remainder, EXAMPLE_LIMIT - len(chosen)))
    return [example(records, refs[i]) for i in chosen]


def pattern(records, refs, variants, label=None):
    source_ids = sorted({records[r["unit"]].source for r in refs})
    return {
        "label": label or variants[0],
        "count": len(refs),
        "source_count": len(source_ids),
        "source_ids": source_ids,
        "variants": variants,
        "examples": best_examples(records, refs),
    }


@dataclass(frozen=True, slots=True)
class PhraseSpan:
    width: int
    word_count: int
    starts: tuple[int, ...]

    def contains(self, other: "PhraseSpan") -> bool:
        return all(
            start <= inside and start + self.width >= inside + other.width
            for start, inside in zip(self.starts, other.starts, strict=True)
        )


def word_boundaries(tokens: list[Token]) -> tuple[int, ...] | None:
    # Normalization can expand a single Unicode token into several words.
    counts = [len(word.split()) for word, _, _ in tokens]
    if all(count == 1 for count in counts):
        return None
    return tuple(accumulate(counts, initial=0))


def split_words(tokens: list[Token], start: int, width: int):
    for index in range(start, start + width):
        yield from tokens[index][0].split()


def distinctive_phrases(records):
    # Search within sentences and keep their offsets in the original record.
    sentences = [
        (index, start, record.text[start:end])
        for index, record in enumerate(records)
        for start, end in segment(record.text, "sentence")
    ]
    token_units = index_tokens(
        [text for _, _, text in sentences],
        normalization="normalized",
        language=STEMMING_LANGUAGE,
        typo_edits=TYPO_EDITS,
    )
    boundaries = [word_boundaries(tokens) for tokens in token_units]
    candidates: dict[tuple[int, ...], list[PhraseSpan]] = defaultdict(list)
    frequencies = {}
    for width, positions in iter_spans(token_units, PHRASE_MIN_OCCURRENCES, None):
        unit, start = positions[0]
        word_offsets = boundaries[unit]
        word_count = width
        if word_offsets is not None:
            word_count = word_offsets[start + width] - word_offsets[start]
        refs = non_overlapping(positions, width)
        if word_count == 1:
            word = next(split_words(token_units[unit], start, width))
            frequencies[word] = len(refs)
        if len(refs) < PHRASE_MIN_OCCURRENCES:
            continue

        signature = tuple(unit for unit, _ in refs)
        starts = tuple(start for _, start in refs)
        accepted = candidates[signature]
        span = PhraseSpan(width, word_count, starts)
        # Containment is transitive. Keep the longer span, or the first one
        # found when lengths tie, just as in a stable longest-first pass.
        if any(
            other.word_count >= word_count and other.contains(span)
            for other in accepted
        ):
            continue
        accepted[:] = [
            other
            for other in accepted
            if word_count <= other.word_count or not span.contains(other)
        ]
        accepted.append(span)

    total = sum(frequencies.values())
    ranked = []
    for signature, group in candidates.items():
        for span in sorted(group, key=lambda span: -span.word_count):
            words = list(
                split_words(token_units[signature[0]], span.starts[0], span.width)
            )
            location_refs = []
            for sentence, start in zip(signature, span.starts, strict=True):
                unit, offset, _ = sentences[sentence]
                tokens = token_units[sentence]
                location_refs.append(
                    {
                        "unit": unit,
                        "start": offset + tokens[start][1],
                        "end": offset + tokens[start + span.width - 1][2],
                    }
                )
            variants = Counter(quote(records, ref) for ref in location_refs)
            item = pattern(
                records, location_refs, [text for text, _ in variants.most_common()]
            )
            information = sum(
                math.log1p(total / frequencies.get(word, 1)) for word in words
            ) / len(words)
            # Balance distinct wording and recurrence without letting length dominate.
            length_weight = 1 + math.log(len(words)) / 3
            score = math.sqrt(item["count"]) * information**2 * length_weight
            ranked.append((score, item))
    ranked.sort(
        key=lambda pair: (-pair[0], -pair[1]["count"], pair[1]["label"].casefold())
    )
    return [item for _, item in ranked]


def report_passages(records):
    return prepare_passages(
        [record.text for record in records],
        window_words=PASSAGE_WORDS,
        overlap_words=PASSAGE_OVERLAP_WORDS,
    )


def match_passages(records, passages, vectors):
    edges = iter_pairs(passages, vectors, threshold=SIMILARITY_THRESHOLD)
    ranked = []
    for group in group_families(passages, edges):
        representative = passages[group["representative"]]["text"]
        forms = dict.fromkeys(
            [representative, *(passages[i]["text"] for i in group["members"])]
        )
        if len({form.casefold() for form in forms}) < 2:
            continue
        item = pattern(records, group["occurrences"], list(forms), representative)
        ranked.append((group["minimum_pair_similarity"], item))
    ranked.sort(
        key=lambda pair: (-pair[1]["count"], -pair[0], pair[1]["label"].casefold())
    )
    return [item for _, item in ranked], len(passages) * (len(passages) - 1) // 2


def related_ideas(records, *, model_path, model_cache, local_files_only):
    passages = report_passages(records)
    vectors = embed_passages(
        passages,
        model=DEFAULT_MODEL,
        model_cache=model_cache,
        local_files_only=local_files_only,
        model_path=model_path,
    )
    return match_passages(records, passages, vectors)


def matching_settings():
    """Describe the parameters used for matching and displaying examples."""
    return {
        "phrase_min_occurrences": PHRASE_MIN_OCCURRENCES,
        "stemming_language": STEMMING_LANGUAGE,
        "typo_edits": TYPO_EDITS,
        "passage_words": PASSAGE_WORDS,
        "passage_overlap_words": PASSAGE_OVERLAP_WORDS,
        "passage_model": DEFAULT_MODEL,
        "similarity_threshold": SIMILARITY_THRESHOLD,
        "example_limit": EXAMPLE_LIMIT,
    }


def build_report(
    sources: list[dict[str, str]],
    *,
    model_path: Path | None = None,
    model_cache: Path | None = None,
    local_files_only: bool = False,
    progress: Callable[[str], None] | None = None,
) -> dict:
    """Find distinct repeats and related passages without creating output files."""
    if progress is not None:
        progress("reading")
    records = read_sources(sources)
    if not records:
        raise ValueError("Paste text or choose a file that contains text.")
    if progress is not None:
        progress("phrases")
    phrases = distinctive_phrases(records)
    if progress is not None:
        progress("passages")
    ideas, comparisons = related_ideas(
        records,
        model_path=model_path,
        model_cache=model_cache,
        local_files_only=local_files_only,
    )
    return report_results(records, phrases, ideas, comparisons)


def report_results(records, phrases, ideas, comparisons):
    return {
        "sources": len({record.source for record in records}),
        "units": len(records),
        "words_analyzed": sum(
            1
            for record in records
            for match in WORD.finditer(record.text)
            if any(character.isalnum() for character in match.group())
        ),
        "phrases": phrases,
        "ideas": ideas,
        "passages_compared": comparisons,
        "similarity_threshold": SIMILARITY_THRESHOLD,
        "settings": matching_settings(),
    }
