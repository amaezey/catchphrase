# /// script
# requires-python = "==3.13.*"
# dependencies = [
#     "fastembed==0.9.1",
#     "numpy==2.5.5",
#     "rapidfuzz==3.14.5",
#     "snowballstemmer==3.0.1",
# ]
# ///
"""Find recurring wording and candidate paraphrases in plain text or JSONL."""

import argparse
import hashlib
import heapq
import json
import math
import platform
import re
import sys
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

import snowballstemmer

from families import group_families
from lexical import iter_repeats

DEFAULT_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
BOUNDARIES = {
    "sentence": re.compile(r"(?<=[.!?])\s+|(?<=[。！？])|\n+"),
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


def records(text, is_jsonl, key, source):
    if not is_jsonl:
        yield 1, text
        return
    for line, raw in enumerate(text.split("\n"), 1):
        if not raw.strip():
            continue
        try:
            record = json.loads(raw)
        except json.JSONDecodeError as error:
            raise ValueError(f"{source}:{line}: {error.msg}") from error
        if not isinstance(record, dict) or not isinstance(record.get(key), str):
            raise TypeError(f"{source}:{line}: expected a string field named {key!r}")
        yield line, record[key]


def load_inputs(args):
    sources, units, texts = [], [], []
    for name in args.inputs:
        data = sys.stdin.buffer.read() if name == "-" else Path(name).read_bytes()
        source = len(sources)
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise ValueError(f"{name}: input must be UTF-8") from error
        is_jsonl = args.input_format == "jsonl" or (
            args.input_format == "auto"
            and Path(name).suffix.lower() in (".jsonl", ".ndjson")
        )
        count = 0
        for record, body in records(text, is_jsonl, args.text_key, name):
            count += 1
            for start, end in segment(body, args.unit):
                units.append(
                    {
                        "unit": len(units),
                        "source": source,
                        "record": record,
                        "start": start,
                        "end": end,
                    }
                )
                texts.append(body[start:end])
        sources.append(
            {
                "name": name,
                "format": "jsonl" if is_jsonl else "text",
                "records": count,
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    return sources, units, texts


def write_jsonl(path, rows):
    count = 0
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
            count += 1
    return count


def read_jsonl(path):
    with path.open(encoding="utf-8") as stream:
        yield from map(json.loads, stream)


def fingerprint(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def file_inventory(root):
    return {
        path.relative_to(root).as_posix(): fingerprint(path)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def run_lexical(args, directory, texts):
    language = None if args.stem_language == "none" else args.stem_language
    modes = (
        ("exact", "normalized")
        if args.normalization == "both"
        else (args.normalization,)
    )
    result = {}
    for mode in modes:
        path = directory / f"{mode}.jsonl"
        count = write_jsonl(
            path,
            iter_repeats(
                texts,
                minimum_occurrences=args.min_phrase_occurrences,
                minimum_words=args.min_words,
                maximum_words=args.max_words,
                normalization=mode,
                language=language,
                typo_edits=args.typo_edits,
            ),
        )
        preview = heapq.nlargest(
            args.preview,
            read_jsonl(path),
            key=lambda row: (
                len(row["phrase"].split()) * math.log2(row["occurrence_count"])
            ),
        )
        result[mode] = {
            "candidate_count": count,
            "highlights": [
                {
                    "phrase": record["phrase"],
                    "example": max(record["forms"], key=record["forms"].__getitem__),
                    "occurrence_count": record["occurrence_count"],
                    "unit_count": record["unit_count"],
                }
                for record in preview
            ],
        }
    return result


def run_semantic(args, directory, texts):
    from semantic import embed_passages, iter_pairs, prepare_passages

    passages = prepare_passages(
        texts,
        window_words=args.window_words,
        overlap_words=args.overlap_words,
    )
    write_jsonl(directory / "passages.jsonl", passages)
    embeddings = embed_passages(
        passages,
        model=args.model,
        model_cache=args.model_cache,
        local_files_only=args.local_files_only,
        model_path=args.model_path,
    )
    pair_file = directory / "semantic_pairs.jsonl"
    pair_count = write_jsonl(
        pair_file,
        iter_pairs(
            passages,
            embeddings,
            threshold=args.semantic_threshold,
            batch_size=args.batch_size,
        ),
    )
    family_file = directory / "semantic_families.jsonl"
    family_count = write_jsonl(
        family_file, group_families(passages, read_jsonl(pair_file))
    )
    preview = heapq.nlargest(
        args.preview,
        read_jsonl(family_file),
        key=lambda row: (
            len(row["members"]) > 1,
            row["occurrence_count"],
            row["minimum_pair_similarity"],
        ),
    )
    passage_count = len(passages)
    return {
        "passages": passage_count,
        "distinct_pairs_compared": passage_count * (passage_count - 1) // 2,
        "qualifying_pairs_including_self_pairs": pair_count,
        "families": family_count,
        "highlights": [
            {
                "passage": passages[row["representative"]]["text"],
                "distinct_wordings": len(row["members"]),
                "occurrence_count": row["occurrence_count"],
            }
            for row in preview
        ],
    }


def settings(args):
    return {
        key: str(value) if isinstance(value, Path) else value
        for key, value in vars(args).items()
        if key not in {"inputs", "output"}
    }


def analyze(args):
    output = args.output
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Output already exists: {output}")
    if args.model_path is not None and not args.model_path.is_dir():
        raise ValueError(
            "--model-path must point to a directory with the local model files"
        )
    sources, units, texts = load_inputs(args)
    engine_files = ("recurring_text.py", "lexical.py", "semantic.py", "families.py")
    module_dir = Path(__file__).resolve().parent
    summary = {
        "sources": sources,
        "units": len(units),
        "settings": settings(args),
        "python": platform.python_version(),
        "dependencies": {
            name: version(name)
            for name in ("fastembed", "numpy", "rapidfuzz", "snowballstemmer")
        },
        "code_sha256": {name: fingerprint(module_dir / name) for name in engine_files},
    }
    lock = module_dir / "recurring_text.py.lock"
    if lock.is_file():
        summary["dependency_lock_sha256"] = fingerprint(lock)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".recurring-text-", dir=output.parent) as temporary:
        directory = Path(temporary) / "results"
        directory.mkdir()
        write_jsonl(directory / "units.jsonl", units)
        if args.mode != "semantic":
            summary["lexical"] = run_lexical(args, directory, texts)
        if args.mode != "lexical":
            summary["semantic"] = run_semantic(args, directory, texts)
            if args.model_path is not None:
                summary["model_sha256"] = file_inventory(args.model_path)
        (directory / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
            encoding="utf-8",
        )
        directory.rename(output)
    return summary


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "inputs", nargs="+", help="UTF-8 text files, JSONL files, or '-' for stdin"
    )
    parser.add_argument(
        "--output", "-o", type=Path, required=True, help="new results directory"
    )
    parser.add_argument(
        "--input-format", choices=("auto", "text", "jsonl"), default="auto"
    )
    parser.add_argument(
        "--text-key", default="text", help="JSONL text field (default: %(default)s)"
    )
    parser.add_argument(
        "--unit", choices=("record", "paragraph", "sentence"), default="record"
    )
    parser.add_argument("--mode", choices=("all", "lexical", "semantic"), default="all")
    parser.add_argument(
        "--preview",
        type=int,
        default=12,
        help="highlights per section (default: %(default)s)",
    )
    lexical = parser.add_argument_group("lexical search")
    lexical.add_argument(
        "--normalization", choices=("both", "exact", "normalized"), default="both"
    )
    lexical.add_argument(
        "--stem-language",
        choices=("none", *sorted(snowballstemmer.algorithms())),
        default="english",
    )
    lexical.add_argument("--typo-edits", choices=(0, 1, 2), type=int, default=1)
    lexical.add_argument("--min-phrase-occurrences", type=int, default=2)
    lexical.add_argument("--min-words", type=int, default=1)
    lexical.add_argument("--max-words", type=int, help="optional phrase length limit")
    semantic = parser.add_argument_group("semantic search")
    semantic.add_argument(
        "--model", default=DEFAULT_MODEL, help="FastEmbed model (default: %(default)s)"
    )
    semantic.add_argument(
        "--model-cache", type=Path, help="directory used to cache model weights"
    )
    semantic.add_argument(
        "--model-path", type=Path, help="use and hash a specific local model directory"
    )
    semantic.add_argument(
        "--local-files-only",
        action="store_true",
        help="use locally available model files",
    )
    semantic.add_argument("--semantic-threshold", type=float, default=0.70)
    semantic.add_argument("--window-words", type=int, default=64)
    semantic.add_argument("--overlap-words", type=int, default=18)
    semantic.add_argument(
        "--batch-size", type=int, default=128, help="semantic comparison block size"
    )
    args = parser.parse_args(argv)
    if args.inputs.count("-") > 1:
        parser.error("stdin may be listed only once")
    if args.min_phrase_occurrences < 2 or args.min_words < 1:
        parser.error(
            "--min-phrase-occurrences must be at least 2 and --min-words at least 1"
        )
    if args.max_words is not None and args.max_words < args.min_words:
        parser.error("--max-words must be at least --min-words")
    if not 0 <= args.overlap_words < args.window_words:
        parser.error(
            "--overlap-words must be nonnegative and smaller than --window-words"
        )
    if not -1 <= args.semantic_threshold <= 1:
        parser.error("--semantic-threshold must be between -1 and 1")
    if args.preview < 0 or args.batch_size < 1:
        parser.error("--preview must be nonnegative and --batch-size must be positive")
    return args


def main():
    if sys.argv[1:2] == ["--app"]:
        from app_server import main as run_app

        run_app(sys.argv[2:])
        return
    args = parse_args()
    try:
        summary = analyze(args)
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        sys.exit(f"recurring-text: {error}")
    print(f"Analyzed {summary['units']:,} units from {len(summary['sources'])} inputs.")
    for mode, result in summary.get("lexical", {}).items():
        print(f"{mode.capitalize()} wording candidates: {result['candidate_count']:,}")
    if "semantic" in summary:
        result = summary["semantic"]
        print(
            f"Semantic candidate families: {result['families']:,} from {result['distinct_pairs_compared']:,} pairs"
        )
    print(f"Results: {args.output / 'summary.json'}")


if __name__ == "__main__":
    main()
