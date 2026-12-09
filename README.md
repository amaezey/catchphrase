# Catchphrase

Catchphrase finds repeated words, phrases, and ideas in AI chat exports and plain text. In the browser, it filters out agent replies from supported exports and searches your messages.

## Install

[Command line](#command-line) · [Local site](#local-site) · [Open the website](https://billiemaekennedy.com/catchphrase)

### Command line

Install `uv` to set up Python and run Catchphrase. [uv installation instructions](https://docs.astral.sh/uv/getting-started/installation/)

Then clone Catchphrase with Git and install its Python packages.

```sh
git clone https://github.com/amaezey/catchphrase.git
cd catchphrase
uv sync --locked --script recurring_text.py
```

`uv` downloads Python 3.13 if it cannot find it and fetches missing packages from PyPI. [Example search](#example-search)

### Local site

Follow the [same installation steps](#command-line) to get the repository and install the Python packages. Then run this from the `catchphrase` folder to open the local copy in your browser.

```sh
uv run --locked --script recurring_text.py --app
```

On macOS, the [`Recurring Text.command`](Recurring%20Text.command) launcher in the repository opens Catchphrase in your browser. Press **Ctrl+C** to stop the server.

#### Run offline

For offline passage matching, search the [bundled sample](tests/fixtures/uploads/01-plain.txt) in the local copy while online. Catchphrase fetches missing MiniLM model files from Hugging Face.

Once Python, the packages, and the model are ready, start the local copy offline.

```sh
uv run --offline --locked --script recurring_text.py --app --local-files-only
```

## Usage

### Command line

The CLI searches UTF-8 text in full or reads a field from each JSONL or NDJSON record. It includes any agent replies in that text. Use the browser to [filter chat exports by speaker](#transcript-uploads).

#### Example search

This command searches an example transcript from the repository. Run it from the `catchphrase` folder after [installation](#command-line).

```sh
uv run --locked --script recurring_text.py \
  tests/fixtures/uploads/01-plain.txt --mode lexical --output example-results
```

The command writes to `example-results/` in your current folder. Read the summary and the first five rows of the wording results.

```sh
cat example-results/summary.json
head -n 5 example-results/normalized.jsonl
```

#### Search your files

The example below searches `chat one.txt` and `chat two.txt` in your current folder. Replace those names with your file paths and keep the quotes. The command saves the results in `two-results/`.

```sh
uv run --locked --script recurring_text.py \
  "chat one.txt" "chat two.txt" --mode lexical --output two-results
```

Use a folder name that does not exist yet for `--output`.

To search the `.txt` files in one folder, replace the folder path below and keep the `*.txt` outside the quotes.

```sh
uv run --locked --script recurring_text.py \
  "$HOME/Documents/transcripts/"*.txt --mode lexical --output folder-results
```

Use one object per line for JSONL and NDJSON. The default field is `text`. Use `--text-key message` to read a different field, and `- --input-format jsonl` to read JSONL from a pipe.

```sh
printf '%s\n' '{"message":"Keep a paper trail."}' '{"message":"Keep a paper trail."}' |
  uv run --locked --script recurring_text.py - --input-format jsonl \
    --text-key message --mode lexical --output piped-results
```

#### Search options

The default `--mode all` searches wording and passages. Use `--mode lexical` to skip passage matching. The CLI includes overlapping wording matches in its counts.

- Use `--unit sentence` or `--unit paragraph` to set wording boundaries. The default is one unit per file or JSONL record.
- Set length with `--min-words` and `--max-words`. Set the repeat count with `--min-phrase-occurrences`.
- Use `--stem-language none` and `--typo-edits 0` to turn off word ending and spelling matches.
- Set the passage cutoff with `--semantic-threshold`. The default is 0.70. Use `--model`, `--window-words`, and `--overlap-words` to choose the model and window size.
- Use `--model-path` for a directory with model files or `--local-files-only` to prevent model downloads.

Run `uv run --locked --script recurring_text.py --help` for the full list.

#### Output files

Every run writes `summary.json` and `units.jsonl`. The mode controls which other files appear. `--normalization` selects exact wording results, normalized results, or both.

| File | Contents |
| --- | --- |
| `summary.json` | Result counts, highlights, settings, and file hashes |
| `exact.jsonl` | Matching word sequences, ignoring case and punctuation between words |
| `normalized.jsonl` | Repeats that also allow spelling and word-ending variants |
| `semantic_families.jsonl` | Groups of similar or identical passages |
| `semantic_pairs.jsonl` | Pairs that meet the similarity cutoff, including exact repeats |
| `passages.jsonl` | Passage text and its locations in the input |
| `units.jsonl` | Source, record number, and offsets for each unit of text |

Both wording files include original forms, counts, and offsets. Offsets start at zero and exclude the end position. JSONL record numbers are line numbers.

### Browser

The website and the local copy use the same transcript formats, upload limits, and fixed matching rules.

#### Transcript uploads

The script reads the file structure to detect the transcript format. It then uses sender fields or event types to select your messages. For ambiguous uploads, choose a format in the file list.

| Source | File to upload | How the script identifies your messages |
| --- | --- | --- |
| Claude account | `conversations.json` or a ZIP with one `conversations.json` | A `human` or `user` sender in `chat_messages` |
| Claude Code | Session log in JSONL | A `user` record with a `user` message role |
| Codex | Rollout in JSONL or `.jsonl.zst` | User message events and text blocks marked as user input |
| T3 | JSON or JSONL message export. Use this export for Antigravity sessions via T3. | Both `role` and `createdBy` must be `user` |
| Antigravity Desktop | `transcript_full.jsonl` from a direct session. Confirm **Direct Antigravity session** in the file list. | `USER_EXPLICIT` steps with `USER_INPUT` text |
| Other chat exports | JSON, JSONL, or NDJSON with speaker fields | A `user` or `human` role or sender |
| Labelled text | Text with speaker labels such as `User:` and `Assistant:` | Choose **Keep user messages** in the file list |

The script searches pasted text and plain text or Markdown without speaker labels in full. Choose **Read all text** where available to include all speakers.

> **Compressed `.zst` files**
>
> The website opens these files in your browser. For the local browser interface, install `zstd` or decompress them before uploading.

##### Upload limits

Attach a supported ZIP or `.zst` file with **Choose files**. Catchphrase unpacks the transcript for analysis.

- The **16 MiB limit per search** counts all files and pasted text after encoding. Encoding adds about a third to a compressed file's size. With no other inputs, the compressed file must be smaller than 12 MiB on disk.
- The **64 MiB limit per compressed transcript** applies after Catchphrase unpacks the file.

#### Matching criteria

##### Words and catchphrases

- To report a **word or catchphrase**, the script requires at least two non-overlapping occurrences across the included text. It ignores case and groups some spelling and word-ending variants.
- For **Words**, the script skips numbers, common grammar words, and chat reactions.
- A **catchphrase** is a sequence of consecutive words in one clause. Common grammar words count toward phrase length. The script requires at least two content words.
- The script rejects phrases that end in a connector such as ‘of’ or ‘and’.
- A **two- or three-word catchphrase** with two content words also needs varied surrounding words.

##### Similar passages

A passage is a sentence, a line, or an excerpt from a longer sentence or line. The script compares passages across all included text.

1. The script splits long sentences and lines into windows of up to 64 words, with 18 words of overlap. It keeps passages with at least 8 words and 3 distinct content words.
2. MiniLM converts each passage into a vector that represents its wording in context. The script uses cosine similarity to score each pair of vectors.
3. The script reports a group when every pair scores at least 0.70 and the group has at least two different wordings at non-overlapping locations.

## Privacy

- Analysis runs on your device. Your transcripts, pasted text, and results stay there.
- Netlify serves the website and its bundled software. Web requests share connection details such as your IP address.
- On the website, the browser loads about 90 MB of model files when it has passages to compare. It fetches missing files from Hugging Face. [Hugging Face privacy policy](https://huggingface.co/privacy)

## Development

Install the pinned runtimes with Mise. Run these commands from the repository folder.

```sh
npm ci
vale sync
uv sync --locked --script recurring_text.py
git config core.hooksPath .githooks
```

- `npm run dev` starts the local interface at `http://127.0.0.1:52515`.
- `npm run build:web` builds the website version in `dist/web`.
- Before pushing, run `npm test`, `npm run typecheck`, `npm run lint`, and `npm run lint:prose`.

### Repository layout

```text
.
├── catchphrase/
├── licenses/
├── scripts/
├── tests/
│   └── fixtures/
│       └── uploads/
├── web/
├── Recurring Text.command
└── recurring_text.py
```

### Third-party software

[Browser software notices](licenses/THIRD-PARTY.txt) · [JavaScript dependencies](package.json) · [Python lockfile](recurring_text.py.lock)
