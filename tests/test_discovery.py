"""Regression checks for occurrence counting, offsets, and grouping."""

import json
import unittest
from unittest.mock import patch

import numpy as np

from catchphrase.families import group_families
from catchphrase.lexical import iter_repeats
from catchphrase.report import (
    build_report,
    distinctive_phrases,
    match_passages,
    read_sources,
    report_passages,
    source_excerpt,
)
from catchphrase.semantic import iter_pairs, prepare_passages


def phrases(texts, normalization="exact", **options):
    settings = {
        "minimum_occurrences": 2,
        "minimum_words": 2,
        "maximum_words": None,
        "normalization": normalization,
        "language": "english",
        "typo_edits": 1,
    } | options
    return {row["phrase"]: row for row in iter_repeats(texts, **settings)}


class DiscoveryTests(unittest.TestCase):
    def test_report_word_results_omit_grammar_words_and_chat_reactions(self):
        text = (
            "And. ＡＮＤ. To. to. A. a. We. we. It. it. "
            "LOLol. lolol. HaHa. hahaha. "
            "Sprocket. sprockets. Golang. Golang."
        )
        sources = [{"name": "chat.txt", "text": text}]
        report = distinctive_phrases(read_sources(sources))
        self.assertEqual(
            {row["label"].casefold(): row["count"] for row in report},
            {"sprocket": 2, "golang": 2},
        )
        self.assertIn("and", phrases([text], minimum_words=1))

    def test_catchphrases_require_distinctive_wording_and_boundaries(self):
        messages = [
            "Look at the meter. Are you serious? Try again. Check the brass compass before leaving. Review levels, restore power safely.",
            "Look at the switch. Are you serious? Try again. The brass compass points west. Check levels, restore power quickly.",
            "Look at the chart. Are you serious? Try again. A brass compass fell. You absolute clown.",
            "You absolute clown. Run build.py carefully.",
            "You absolute clown. Run build.py slowly.",
        ]
        source = {
            "name": "messages.jsonl",
            "text": "\n".join(json.dumps({"text": message}) for message in messages),
        }
        results = {
            row["label"].casefold(): row["count"]
            for row in distinctive_phrases(read_sources([source]))
        }
        self.assertEqual(results["brass compass"], 3)
        for fragment in (
            "look at",
            "are you serious",
            "try again",
            "levels, restore power",
            "you absolute clown",
            "absolute clown",
            "run build.py",
        ):
            self.assertNotIn(fragment, results)

    def test_report_counts_words_in_the_text_actually_analyzed(self):
        sources = [
            {"name": "notes.txt", "text": "- One more thought."},
            {
                "name": "chat.json",
                "text": json.dumps(
                    [
                        {"role": "user", "content": "Keep a paper trail."},
                        {"role": "assistant", "content": "I will do that."},
                        {"role": "user", "content": "Yes."},
                    ]
                ),
            },
        ]
        with patch("catchphrase.report.related_ideas", return_value=([], 0)):
            report = build_report(sources)
        self.assertEqual(report["words_analyzed"], 8)
        self.assertEqual(report["units"], 3)

    def test_report_keeps_jsonl_line_numbers_and_collapses_duplicate_fragments(self):
        sources = [
            {
                "name": "notes.jsonl",
                "text": '{"text":"Keep a paper trail."}\n\n'
                '{"text":"Please keep a paper trail."}',
            }
        ]
        report = distinctive_phrases(read_sources(sources))
        phrases = {row["label"].casefold(): row for row in report}
        self.assertNotIn("paper trail", phrases)
        self.assertEqual(
            [ref["label"] for ref in phrases["keep a paper trail"]["examples"]],
            ["notes.jsonl · record on line 1", "notes.jsonl · record on line 3"],
        )

    def test_source_links_round_trip_to_the_submitted_record(self):
        context = "Prior thought. " * 24 + "😃 "
        sources = [
            {
                "name": "notes.jsonl",
                "text": '{"text":"One earlier note."}\n\n'
                + json.dumps({"text": context + "Keep a paper trail."}),
            },
            {"name": "second.txt", "text": "Please keep a paper trail."},
        ]
        report = distinctive_phrases(read_sources(sources))
        phrase = next(
            row for row in report if row["label"].lower() == "keep a paper trail"
        )
        self.assertEqual(phrase["source_ids"], [0, 1])
        reference = next(ref for ref in phrase["examples"] if ref["source_id"] == 0)
        self.assertEqual(reference["record_index"], 1)
        self.assertEqual(reference["label"], "notes.jsonl · record on line 3")
        self.assertNotEqual(reference["before"], context)
        excerpt = source_excerpt(sources[reference["source_id"]], reference)
        self.assertEqual(excerpt["match"], "Keep a paper trail")
        self.assertEqual(excerpt["before"], context)
        self.assertEqual(excerpt["label"], reference["label"])
        with self.assertRaises(ValueError):
            source_excerpt(sources[0], reference | {"record_index": -1})

    def test_report_keeps_a_shorter_span_with_an_additional_occurrence(self):
        words = [f"token{index:03}" for index in range(96)]
        passage = " ".join(words)
        excerpt = " ".join(words[12:18])
        sources = [
            {"name": "first.txt", "text": passage},
            {"name": "second.txt", "text": passage},
            {"name": "excerpt.txt", "text": excerpt},
        ]
        report = distinctive_phrases(read_sources(sources))
        self.assertEqual(
            {row["label"]: row["count"] for row in report},
            {passage: 2, excerpt: 3},
        )

    def test_wording_within_one_document_preserves_original_offsets(self):
        text = "cafe\u0301 noir. Café noir."
        row = phrases([text])["café noir"]
        self.assertEqual(row["unit_count"], 1)
        self.assertEqual(row["occurrence_count"], 2)
        self.assertEqual(
            [text[ref["start"] : ref["end"]] for ref in row["occurrences"]],
            ["cafe\u0301 noir", "Café noir"],
        )

    def test_corpus_typos_and_inflections(self):
        texts = ["warm blankets", "warm blanket", "warm blanket", "warm blnaket"]
        exact = phrases(texts)["warm blanket"]
        normalized = phrases(texts, "normalized")["warm blanket"]
        self.assertEqual(exact["occurrence_count"], 2)
        self.assertEqual(normalized["occurrence_count"], 4)

    def test_overlapping_windows_do_not_make_a_repeat(self):
        passages = prepare_passages(
            ["Pepper the broth. Bring the broth to a boil."],
            window_words=20,
            overlap_words=0,
        )
        ids = {p["text"]: p["id"] for p in passages}
        vectors = np.ones((len(passages), 1), dtype=np.float32)
        for batch_size in (1, 2, 128):
            pairs = list(
                iter_pairs(passages, vectors, threshold=0.99, batch_size=batch_size)
            )
            self.assertEqual(
                [(pair["left"], pair["right"]) for pair in pairs],
                [(ids["Pepper the broth."], ids["Bring the broth to a boil."])],
            )

    def test_report_passages_skip_fragments_and_keep_sentence_offsets(self):
        sentence = "“Keep the signed delivery receipt filed with the original invoice.”"
        second = "Document any missing items in the notes before closing the audit."
        source = {
            "name": "notes.md",
            "text": f"About the receipt. This is the one of the two.\n- {sentence} {second}",
        }
        records = read_sources([source])
        passages = report_passages(records)
        self.assertEqual([passage["text"] for passage in passages], [sentence, second])
        for passage in passages:
            (ref,) = passage["occurrences"]
            self.assertEqual(source["text"][ref["start"] : ref["end"]], passage["text"])

    def test_report_passages_window_long_lines_without_counting_overlaps(self):
        words = [f"section{index}" for index in range(70)]
        excerpts = [" ".join(words[:64]), " ".join(words[46:])]
        records = read_sources([{"name": "long.txt", "text": " ".join(words)}])
        passages = report_passages(records)
        self.assertEqual([passage["text"] for passage in passages], excerpts)
        vectors = np.ones((len(passages), 1), dtype=np.float32)
        self.assertEqual(match_passages(records, passages, vectors), ([], 1))

        repeated = read_sources(
            [
                {"name": "long.txt", "text": " ".join(words)},
                {"name": "repeat.txt", "text": excerpts[0]},
            ]
        )
        self.assertEqual(
            match_passages(repeated, report_passages(repeated), vectors), ([], 1)
        )

    def test_report_passage_examples_start_with_two_different_wordings(self):
        first = "Keep the signed delivery receipt filed with the original invoice."
        punctuated = (
            "KEEP THE SIGNED DELIVERY RECEIPT, filed with the original invoice!"
        )
        reworded = (
            "Store the proof of delivery alongside the original billing paperwork."
        )
        records = read_sources(
            [
                {"name": "first.txt", "text": first},
                {"name": "second.txt", "text": punctuated},
                {"name": "third.txt", "text": reworded},
            ]
        )
        passages = report_passages(records)
        vectors = np.ones((len(passages), 1), dtype=np.float32)
        self.assertEqual(
            match_passages(records[:2], passages[:2], vectors[:2]), ([], 1)
        )
        (group,), comparisons = match_passages(records, passages, vectors)
        self.assertEqual(comparisons, 3)
        self.assertEqual(group["count"], 3)
        self.assertEqual(
            [example["match"] for example in group["examples"][:2]], [first, reworded]
        )

    def test_exact_passage_repeat_inside_one_document(self):
        passages = prepare_passages(
            ["Pepper the broth. Pepper the broth."],
            window_words=20,
            overlap_words=0,
        )
        vectors = np.ones((len(passages), 1), dtype=np.float32)
        pairs = list(iter_pairs(passages, vectors, threshold=0.99))
        self.assertEqual(pairs, [{"left": 0, "right": 0, "score": 1.0}])
        (family,) = group_families(passages, pairs)
        self.assertEqual(family["occurrence_count"], 2)
        self.assertEqual(family["unit_count"], 1)

    def test_semantic_group_does_not_chain(self):
        passages = prepare_passages(["A", "B", "C"], window_words=20, overlap_words=0)
        pairs = [
            {"left": 0, "right": 1, "score": 0.9},
            {"left": 1, "right": 2, "score": 0.8},
        ]
        (family,) = group_families(passages, pairs)
        self.assertEqual(family["members"], [0, 1])


if __name__ == "__main__":
    unittest.main()
