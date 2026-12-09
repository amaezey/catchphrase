"""Split input text while preserving source offsets."""

import re

SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+|(?<=[。！？])|\n+")
BOUNDARIES = {
    "sentence": SENTENCE_BREAK,
    "paragraph": re.compile(r"\r?\n[ \t\r]*\n(?:[ \t\r]*\n)*"),
}


def segment(text, unit):
    start = 0
    boundary = BOUNDARIES.get(unit)
    if boundary is not None:
        for match in boundary.finditer(text):
            if text[start : match.start()].strip():
                yield start, match.start()
            start = match.end()
    if text[start:].strip():
        yield start, len(text)
