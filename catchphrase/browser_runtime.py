"""Run transcript analysis in the browser worker's Python interpreter."""

import json

import numpy as np

from .report import (
    distinctive_phrases,
    match_passages,
    read_sources,
    report_passages,
    report_results,
    source_excerpt,
)
from .transcript_import import inspect_upload


def inspect(body):
    sources = json.loads(body)["sources"]
    return json.dumps({"sources": [inspect_upload(source) for source in sources]})


def excerpt(body):
    request = json.loads(body)
    return json.dumps(source_excerpt(request["sources"][0], request.get("reference")))


class Analysis:
    def __init__(self, body):
        self.records = read_sources(json.loads(body)["sources"])
        if not self.records:
            raise ValueError("Paste text or choose a file that contains text.")

    def find_phrases(self):
        self.phrases = distinctive_phrases(self.records)

    def prepare_passages(self):
        self.passages = report_passages(self.records)
        return json.dumps([passage["text"] for passage in self.passages])

    def finish(self, encoded_vectors):
        vectors = np.asarray(json.loads(encoded_vectors), dtype=np.float32)
        if not self.passages:
            vectors = vectors.reshape(0, 0)
        ideas, comparisons = match_passages(self.records, self.passages, vectors)
        return json.dumps(
            report_results(self.records, self.phrases, ideas, comparisons)
        )
