"""Enumerate repeated word spans, preserving offsets into each input unit."""

import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterator
from sys import platform

type Token = tuple[str, int, int]
type Position = tuple[int, int]
type Context = tuple[int, str]


def _token(text: str, start: int, end: int) -> Token:
    value = unicodedata.normalize("NFKC", text[start:end]).casefold()
    return value.replace("’", "'"), start, end


def _tokenize(text: str) -> list[Token]:
    tokens = []
    start = None
    for position, char in enumerate(text):
        if char.isalnum():
            if start is None:
                start = position
        elif start is not None:
            if unicodedata.category(char).startswith("M"):
                continue
            if char in {"'", "’"} and text[position + 1 : position + 2].isalnum():
                continue
            tokens.append(_token(text, start, position))
            start = None
    if start is not None:
        tokens.append(_token(text, start, len(text)))
    return tokens


def _one_edit_distance(word: str, candidate: str) -> int:
    """Return 0, 1, or 2 for a distance greater than one."""
    if len(word) > len(candidate):
        word, candidate = candidate, word
    if len(candidate) > len(word) + 1:
        return 2
    first = next(
        (index for index, letter in enumerate(word) if letter != candidate[index]),
        len(word),
    )
    if len(word) != len(candidate):
        return 1 if word[first:] == candidate[first + 1 :] else 2
    if first == len(word):
        return 0
    if word[first + 1 :] == candidate[first + 1 :]:
        return 1
    swapped = word[first : first + 2] == candidate[first : first + 2][::-1]
    return 1 if swapped and word[first + 2 :] == candidate[first + 2 :] else 2


def _spelling_aliases(token_units: list[list[Token]], edits: int) -> dict[str, str]:
    if platform == "emscripten":
        if edits != 1:
            raise ValueError("Browser spelling matching supports one edit.")
        edit_distance = _one_edit_distance
    else:
        from rapidfuzz.distance import DamerauLevenshtein

        def edit_distance(word, candidate):
            return DamerauLevenshtein.distance(word, candidate, score_cutoff=edits)

    frequencies = Counter(word for tokens in token_units for word, _, _ in tokens)
    contexts: dict[str, set[Context]] = defaultdict(set)
    neighbors: dict[tuple[str, Context], set[str]] = defaultdict(set)
    for tokens in token_units:
        for position, (word, _, _) in enumerate(tokens):
            # Short tokens and numbers are too easy to collapse accidentally.
            if len(word) < 5 or not word.isalpha():
                continue
            for offset in (-1, 1):
                nearby = position + offset
                if 0 <= nearby < len(tokens):
                    context = offset, tokens[nearby][0]
                    contexts[word].add(context)
                    neighbors[word[0], context].add(word)

    aliases = {}
    for word, clues in contexts.items():
        candidates = set().union(*(neighbors[word[0], clue] for clue in clues))
        ranked = []
        for candidate in candidates:
            if frequencies[candidate] < 2 * frequencies[word]:
                continue
            distance = edit_distance(word, candidate)
            if distance <= edits:
                shared = len(clues.intersection(contexts[candidate]))
                rank = distance, -shared, -frequencies[candidate]
                ranked.append((rank, candidate))
        ranked.sort()
        if ranked and (len(ranked) == 1 or ranked[0][0] < ranked[1][0]):
            aliases[word] = ranked[0][1]
    return aliases


def _normalize(
    token_units: list[list[Token]], language: str | None, typo_edits: int
) -> list[list[Token]]:
    aliases = _spelling_aliases(token_units, typo_edits) if typo_edits else {}
    vocabulary = dict.fromkeys(word for tokens in token_units for word, _, _ in tokens)
    forms = {word: aliases.get(word, word) for word in vocabulary}
    if language is not None:
        import snowballstemmer

        if language not in snowballstemmer.algorithms():
            raise ValueError(f"Unsupported stemming language: {language}")
        stemmer = snowballstemmer.stemmer(language)
        forms = {word: stemmer.stemWord(form) for word, form in forms.items()}
    return [
        [(forms[word], start, end) for word, start, end in tokens]
        for tokens in token_units
    ]


def index_tokens(
    texts: list[str], *, normalization: str, language: str | None, typo_edits: int
) -> list[list[Token]]:
    """Keep normalized tokens alongside their original character offsets."""
    if normalization not in {"exact", "normalized"} or typo_edits < 0:
        raise ValueError(
            "Require a valid normalization mode and nonnegative typo edits"
        )
    token_units = [_tokenize(text) for text in texts]
    if normalization == "normalized":
        return _normalize(token_units, language, typo_edits)
    return token_units


def iter_spans(
    token_units: list[list[Token]],
    minimum_occurrences: int,
    maximum_words: int | None,
) -> Iterator[tuple[int, list[Position]]]:
    """Yield token widths and starts in the order used by the phrase scan."""
    starts: dict[str, list[Position]] = defaultdict(list)
    for unit, tokens in enumerate(token_units):
        for position, (word, _, _) in enumerate(tokens):
            starts[word].append((unit, position))

    pending = [
        (1, positions)
        for positions in starts.values()
        if len(positions) >= minimum_occurrences
    ]
    while pending:
        width, positions = pending.pop()
        yield width, positions
        if width == maximum_words:
            continue
        extensions: dict[str, list[Position]] = defaultdict(list)
        for origin in positions:
            unit, position = origin
            following = position + width
            if following < len(token_units[unit]):
                extensions[token_units[unit][following][0]].append(origin)
        pending.extend(
            (width + 1, matches)
            for matches in extensions.values()
            if len(matches) >= minimum_occurrences
        )


def iter_repeats(
    texts: list[str],
    *,
    minimum_occurrences: int,
    minimum_words: int,
    maximum_words: int | None,
    normalization: str,
    language: str | None,
    typo_edits: int,
) -> Iterator[dict]:
    """Yield recurring spans and their zero-based, half-open character offsets.

    Occurrences can overlap or come from the same unit. A span cannot cross units.
    Exact mode folds case and ignores punctuation separating word tokens.
    Normalized mode can also infer typo aliases and stem word inflections.
    """
    if minimum_occurrences < 2 or minimum_words < 1:
        raise ValueError("Require at least two occurrences and one word")
    if maximum_words is not None and maximum_words < minimum_words:
        raise ValueError("Maximum words must be at least the minimum words")
    token_units = index_tokens(
        texts, normalization=normalization, language=language, typo_edits=typo_edits
    )
    for width, positions in iter_spans(token_units, minimum_occurrences, maximum_words):
        if width < minimum_words:
            continue

        occurrences = []
        forms: Counter[str] = Counter()
        for unit, position in positions:
            start = token_units[unit][position][1]
            end = token_units[unit][position + width - 1][2]
            occurrences.append({"unit": unit, "start": start, "end": end})
            forms[texts[unit][start:end]] += 1

        first_unit, first_position = positions[0]
        first_tokens = token_units[first_unit]
        yield {
            "phrase": " ".join(
                first_tokens[index][0]
                for index in range(first_position, first_position + width)
            ),
            "occurrences": occurrences,
            "occurrence_count": len(occurrences),
            "unit_count": len({unit for unit, _ in positions}),
            "forms": dict(forms),
        }
