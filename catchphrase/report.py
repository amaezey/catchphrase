"""Turn occurrence-level analysis into one browsable report."""

import math
import re
import unicodedata
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from itertools import accumulate, islice
from pathlib import Path

from .families import group_families
from .lexical import Position, Token, index_tokens, iter_spans
from .semantic import (
    DEFAULT_MODEL,
    WORD,
    embed_passages,
    index_passages,
    iter_pairs,
    sentence_spans,
)
from .text import segment
from .transcript_import import inspect_source

EXAMPLE_LIMIT = 12
CONTEXT_CHARS = 100
SOURCE_CONTEXT_CHARS = 1200
SIMILARITY_THRESHOLD = 0.70
PHRASE_MIN_OCCURRENCES = 2
STEMMING_LANGUAGE = "english"
TYPO_EDITS = 1
PASSAGE_MIN_WORDS = 8
PASSAGE_MIN_CONTENT_WORDS = 3
PASSAGE_WORDS = 64
PASSAGE_OVERLAP_WORDS = 18
PASSAGE_TERM = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
PASSAGE_BREAK = re.compile(
    r"(?<=[.!?])\s+|(?<=[.!?][\"'”’)\]])\s+|(?<=[。！？])|[\r\n]+"
)
PASSAGE_PREFIX = re.compile(r"[ \t]*(?:(?:>|[-*+]|\d+[.)])[ \t]+)*")
PHRASE_BREAK = re.compile(
    r"(?<!\w)(?:https?://|file://|~/|/)[^\s<>\"']+"
    r"|(?<!\w)#[\da-f]{3,8}\b(?![\w-])"
    r"|[,;:](?=\s)|[–—]|[.!?][\"”’)](?=\s)|(?<=\w)\.(?=\w)",
    re.IGNORECASE,
)
OPEN_ENDS = frozenset(
    [
        "a",
        "an",
        "the",
        "my",
        "your",
        "its",
        "his",
        "her",
        "our",
        "their",
        "this",
        "these",
        "that",
        "those",
        "and",
        "or",
        "but",
        "nor",
        "if",
        "because",
        "as",
        "than",
        "unless",
        "although",
        "while",
        "about",
        "above",
        "across",
        "after",
        "against",
        "along",
        "among",
        "around",
        "at",
        "before",
        "behind",
        "below",
        "beneath",
        "beside",
        "between",
        "beyond",
        "by",
        "despite",
        "during",
        "except",
        "for",
        "from",
        "in",
        "inside",
        "into",
        "like",
        "near",
        "of",
        "off",
        "on",
        "onto",
        "outside",
        "over",
        "per",
        "since",
        "through",
        "throughout",
        "to",
        "toward",
        "towards",
        "under",
        "underneath",
        "until",
        "upon",
        "via",
        "with",
        "within",
        "without",
    ]
)
# English grammatical and discourse words do not establish a distinctive phrase.
FUNCTION_WORDS = OPEN_ENDS | frozenset(
    [
        "i",
        "me",
        "mine",
        "myself",
        "you",
        "yours",
        "yourself",
        "yourselves",
        "he",
        "him",
        "himself",
        "she",
        "hers",
        "herself",
        "it",
        "itself",
        "we",
        "us",
        "ours",
        "ourselves",
        "they",
        "them",
        "theirs",
        "themselves",
        "there",
        "what",
        "whatever",
        "which",
        "whichever",
        "who",
        "whom",
        "whose",
        "whomsoever",
        "whoever",
        "when",
        "whenever",
        "where",
        "wherever",
        "why",
        "how",
        "however",
        "here",
        "am",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "can",
        "could",
        "do",
        "does",
        "did",
        "doing",
        "done",
        "have",
        "has",
        "had",
        "having",
        "may",
        "might",
        "must",
        "shall",
        "should",
        "will",
        "would",
        "i'm",
        "you're",
        "he's",
        "she's",
        "it's",
        "we're",
        "they're",
        "that's",
        "what's",
        "there's",
        "i've",
        "you've",
        "we've",
        "they've",
        "i'll",
        "you'll",
        "he'll",
        "she'll",
        "it'll",
        "we'll",
        "they'll",
        "i'd",
        "you'd",
        "he'd",
        "she'd",
        "we'd",
        "they'd",
        "isn't",
        "aren't",
        "wasn't",
        "weren't",
        "don't",
        "doesn't",
        "didn't",
        "can't",
        "couldn't",
        "won't",
        "wouldn't",
        "shouldn't",
        "haven't",
        "hasn't",
        "hadn't",
        "ain't",
        "aren't",
        "cannot",
        "dont",
        "doesnt",
        "didnt",
        "cant",
        "couldnt",
        "wont",
        "wouldnt",
        "shouldnt",
        "havent",
        "hasnt",
        "isnt",
        "arent",
        "im",
        "youre",
        "hes",
        "shes",
        "its",
        "were",
        "theyre",
        "ive",
        "youve",
        "weve",
        "theyve",
        "id",
        "all",
        "any",
        "both",
        "each",
        "either",
        "every",
        "few",
        "many",
        "most",
        "much",
        "neither",
        "no",
        "none",
        "other",
        "same",
        "several",
        "some",
        "such",
        "not",
        "never",
        "ever",
        "more",
        "less",
        "only",
        "just",
        "even",
        "again",
        "also",
        "already",
        "almost",
        "still",
        "yet",
        "then",
        "now",
        "once",
        "very",
        "really",
        "so",
        "too",
        "well",
        "rather",
        "quite",
        "instead",
        "hence",
        "thus",
        "yes",
        "yeah",
        "yep",
        "okay",
        "ok",
        "oh",
        "uh",
        "um",
        "first",
        "second",
        "third",
        "please",
        "actually",
        "basically",
        "perhaps",
        "maybe",
        "fuck",
        "fucked",
        "fucking",
        "shit",
        "bullshit",
        "damn",
    ]
)
CHAT_REACTIONS = re.compile(
    r"l+(?:o+l+)+|(?:ha){2,}h?|(?:he){2,}h?|lmao|lmfao|rofl(?:mao)?"
)
MIN_BIGRAM_COUPLING = 0.25
MIN_BIGRAM_REVERSE_COUPLING = 0.15
RARE_WORD_COUPLING = 0.90
MAX_SHORT_EXTENSION_SHARE = 0.85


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


def best_examples(records, refs, *, wording_key=str):
    # Show one of each wording first, then widen the sample across sources.
    first_wordings, first_sources = {}, {}
    for index, ref in enumerate(refs):
        first_wordings.setdefault(wording_key(quote(records, ref)), index)
        first_sources.setdefault(records[ref["unit"]].source, index)
    indices = dict.fromkeys((*first_wordings.values(), *first_sources.values()))
    chosen = list(indices)[:EXAMPLE_LIMIT]
    if len(chosen) < EXAMPLE_LIMIT:
        remainder = (i for i in range(len(refs)) if i not in indices)
        chosen.extend(islice(remainder, EXAMPLE_LIMIT - len(chosen)))
    return [example(records, refs[i]) for i in chosen]


def pattern(records, refs, variants, label=None, *, wording_key=str):
    source_ids = sorted({records[r["unit"]].source for r in refs})
    return {
        "label": label or variants[0],
        "count": len(refs),
        "source_count": len(source_ids),
        "source_ids": source_ids,
        "variants": variants,
        "examples": best_examples(records, refs, wording_key=wording_key),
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


def phrase_sections(text):
    # The report should not join a phrase across a pause or clause boundary.
    for start, end in segment(text, "sentence"):
        for boundary in PHRASE_BREAK.finditer(text, start, end):
            if text[start : boundary.start()].strip():
                yield start, boundary.start()
            start = boundary.end()
        if text[start:end].strip():
            yield start, end


def content_words(text, tokens):
    return [
        word
        for word, left, right in tokens
        if (surface := text[left:right].casefold().replace("’", "'"))
        not in FUNCTION_WORDS
        and any(letter.isalpha() for letter in surface)
    ]


def include_word(text: str, token: Token) -> bool:
    _, left, right = token
    surface = (
        unicodedata.normalize("NFKC", text[left:right]).casefold().replace("’", "'")
    )
    return (
        surface not in FUNCTION_WORDS
        and any(letter.isalpha() for letter in surface)
        and not CHAT_REACTIONS.fullmatch(surface)
    )


def short_contexts(token_units, refs, width):
    contexts = []
    for unit, start in refs:
        tokens = token_units[unit]
        end = start + width
        before = tokens[start - 1][0] if start else None
        after = tokens[end][0] if end < len(tokens) else None
        contexts.append((before, after))
    return contexts


def distinctive_shape(sentences, token_units, refs, width, word_count, frequencies):
    unit, start = refs[0]
    text = sentences[unit][2]
    tokens = token_units[unit][start : start + width]
    if width == 1:
        return True
    meaningful = content_words(text, tokens)
    _, left, right = tokens[-1]
    if len(meaningful) < 2 or text[left:right].casefold() in OPEN_ENDS:
        return False
    if word_count > 3 or len(meaningful) >= 3:
        return True

    contexts = short_contexts(token_units, refs, width)
    varied = {(before, after) for before, after in contexts if before or after}
    if len(varied) < 2:
        return False
    extensions = (
        Counter(before for before, _ in contexts if before),
        Counter(after for _, after in contexts if after),
    )
    dominant = max((count for side in extensions for count in side.values()), default=0)
    if len(refs) >= 4 and dominant / len(refs) > MAX_SHORT_EXTENSION_SHARE:
        return False
    embedded = sum(bool(before and after) for before, after in varied)
    if word_count != 2:
        return embedded >= 2

    # Compare the joint count against uses of each word. A rare word can
    # establish a strong pair even when the more common word stands alone.
    rarer, commoner = sorted(frequencies[word] for word in meaningful)
    coupling = len(refs) / rarer
    strong_pair = (
        coupling >= MIN_BIGRAM_COUPLING
        and len(refs) / commoner >= MIN_BIGRAM_REVERSE_COUPLING
    )
    if strong_pair and embedded >= 2:
        return True
    isolated = contexts.count((None, None))
    return coupling >= RARE_WORD_COUPLING and isolated * 2 < len(refs)


def distinctive_phrases(records):
    # Search within clause boundaries and keep offsets in the original record.
    sentences = [
        (index, start, record.text[start:end])
        for index, record in enumerate(records)
        for start, end in phrase_sections(record.text)
    ]
    token_units = index_tokens(
        [text for _, _, text in sentences],
        normalization="normalized",
        language=STEMMING_LANGUAGE,
        typo_edits=TYPO_EDITS,
    )
    boundaries = [word_boundaries(tokens) for tokens in token_units]
    candidates: dict[tuple[int, ...], list[PhraseSpan]] = defaultdict(list)
    frequencies = Counter(word for tokens in token_units for word, _, _ in tokens)
    for width, positions in iter_spans(token_units, PHRASE_MIN_OCCURRENCES, None):
        unit, start = positions[0]
        word_offsets = boundaries[unit]
        word_count = width
        if word_offsets is not None:
            word_count = word_offsets[start + width] - word_offsets[start]
        if word_count == 1:
            positions = [
                (unit, start)
                for unit, start in positions
                if include_word(sentences[unit][2], token_units[unit][start])
            ]
        refs = non_overlapping(positions, width)
        if len(refs) < PHRASE_MIN_OCCURRENCES:
            continue
        if word_count > 1 and not distinctive_shape(
            sentences, token_units, refs, width, word_count, frequencies
        ):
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
            # Repetition matters, with diminishing returns for very frequent text.
            length_weight = 1 + math.log(min(len(words), 4)) / 5
            if len(words) == 1:
                score = math.sqrt(item["count"]) * information**2
            else:
                score = math.log1p(item["count"]) * information**2 * length_weight
            ranked.append((score, item))
    ranked.sort(
        key=lambda pair: (-pair[0], -pair[1]["count"], pair[1]["label"].casefold())
    )
    return [item for _, item in ranked]


def report_passage_spans(text):
    stride = PASSAGE_WORDS - PASSAGE_OVERLAP_WORDS
    for start, end in sentence_spans(text, PASSAGE_BREAK):
        start = PASSAGE_PREFIX.match(text, start, end).end()
        end = start + len(text[start:end].rstrip())
        words = list(PASSAGE_TERM.finditer(text, start, end))
        for first in range(0, len(words), stride):
            stop = min(first + PASSAGE_WORDS, len(words))
            if stop - first < PASSAGE_MIN_WORDS:
                break
            tokens = [
                (word.group().casefold().replace("’", "'"), word.start(), word.end())
                for word in words[first:stop]
            ]
            if len(set(content_words(text, tokens))) >= PASSAGE_MIN_CONTENT_WORDS:
                left = words[first].start() if first else start
                right = end if stop == len(words) else words[stop - 1].end()
                yield left, right
            if stop == len(words):
                break


def report_passages(records):
    return index_passages([record.text for record in records], report_passage_spans)


def passage_wording(text):
    return tuple(PASSAGE_TERM.findall(text.casefold().replace("’", "'")))


def match_passages(records, passages, vectors):
    edges = iter_pairs(passages, vectors, threshold=SIMILARITY_THRESHOLD)
    ranked = []
    for group in group_families(passages, edges):
        refs = group["occurrences"]
        if len({passage_wording(quote(records, ref)) for ref in refs}) < 2:
            continue
        representative = passages[group["representative"]]["text"]
        forms = dict.fromkeys(
            [representative, *(passages[i]["text"] for i in group["members"])]
        )
        item = pattern(
            records, refs, list(forms), representative, wording_key=passage_wording
        )
        ranked.append((group["minimum_pair_similarity"], item))
    ranked.sort(
        key=lambda pair: (-pair[1]["count"], -pair[0], pair[1]["label"].casefold())
    )
    return [item for _, item in ranked], len(passages) * (len(passages) - 1) // 2


def related_ideas(
    records,
    *,
    model_path,
    model_cache,
    local_files_only,
    progress: Callable[[str], None] | None = None,
    embedding_progress: Callable[[int, int], None] | None = None,
):
    passages = report_passages(records)
    if passages and progress is not None:
        progress("model")
    vectors = embed_passages(
        passages,
        model=DEFAULT_MODEL,
        model_cache=model_cache,
        local_files_only=local_files_only,
        model_path=model_path,
        progress=embedding_progress,
    )
    if progress is not None:
        progress("scoring")
    return match_passages(records, passages, vectors)


def matching_settings():
    """Describe the parameters used for matching and displaying examples."""
    return {
        "phrase_min_occurrences": PHRASE_MIN_OCCURRENCES,
        "bigram_rarer_word_share": MIN_BIGRAM_COUPLING,
        "bigram_commoner_word_share": MIN_BIGRAM_REVERSE_COUPLING,
        "bigram_rare_word_share": RARE_WORD_COUPLING,
        "stemming_language": STEMMING_LANGUAGE,
        "typo_edits": TYPO_EDITS,
        "passage_min_words": PASSAGE_MIN_WORDS,
        "passage_min_content_words": PASSAGE_MIN_CONTENT_WORDS,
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
    embedding_progress: Callable[[int, int], None] | None = None,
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
        progress=progress,
        embedding_progress=embedding_progress,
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
