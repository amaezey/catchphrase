# Catchphrase

Catchphrase finds repeated words, phrases, and ideas in AI chats and plain text. For supported chat exports, it searches your messages and skips AI replies.

## Privacy

- Your transcripts, pasted text, and results stay on your device.
- The website runs the analysis in your browser.
- For passage matching, the browser downloads about 90 MB of model files from Hugging Face when needed.
- Hugging Face receives ordinary connection information, including your IP address. [Hugging Face privacy policy](https://huggingface.co/privacy)

## Use Catchphrase

### Website

[Catchphrase](https://billiemaekennedy.com/catchphrase)

### Local setup

- Download or clone this repository.
- [Install uv](https://docs.astral.sh/uv/getting-started/installation/).
- The first launch may download Python 3.13 and dependencies.
- Passage matching may download model files.

### Command line

- From the repository folder, replace `notes.txt` with your file path and `notes-results` with a new folder name.

```sh
uv run --locked --script recurring_text.py notes.txt --output notes-results
```

- Look in `notes-results/` for `summary.json` and the full JSONL results.
- Use UTF-8 text, JSONL, or NDJSON. Extract the messages you want to search from chat exports first.
- Pass two or more file paths to search them together. Use `-` for standard input.
- JSONL needs one object per line with a `text` field. Use `--text-key` to choose another field.
- For piped JSONL, add `--input-format jsonl`.

#### Command-line flags

- Add flags to the command above. Run `uv run --locked --script recurring_text.py --help` for the full list.
- `--mode lexical` searches for repeated wording and skips passage matching.
- `--unit sentence` or `--unit paragraph` sets the boundaries for wording matches. The default is one unit per file or JSONL record.
- `--min-words`, `--max-words`, and `--min-phrase-occurrences` set phrase length and frequency.
- `--stem-language` changes how word endings match. Use `none` to turn stemming off.
- `--typo-edits 0` turns off spelling variants.
- `--semantic-threshold` sets the cutoff for passage pairs. The default is 0.70.
- `--model`, `--window-words`, and `--overlap-words` choose the model and passage window.

#### Output files

- `summary.json` holds counts, highlights, settings, and hashes. `--preview` sets the number of highlights.
- `exact.jsonl` and `normalized.jsonl` list repeats with original text and offsets. Counts include overlaps.
- `semantic_families.jsonl` lists passage groups. `semantic_pairs.jsonl` lists pairs that meet the threshold, including exact repeats.
- `passages.jsonl` and `units.jsonl` map matches back to the input. Offsets are zero-based and exclude the end position. Record numbers for JSONL are line numbers.
- `--model-path` and `--local-files-only` let you reuse the same model files. Scores near the cutoff can vary across hardware.

### Local browser interface

- The local interface runs in your browser. It uses a server on your computer.
- On macOS, the launcher is [`Recurring Text.command`](Recurring%20Text.command) at the top of the downloaded repository.
- To launch from the terminal, run this from the repository folder.

```sh
uv run --locked --script recurring_text.py --app
```

- Close the launcher's Terminal window to stop the local server.

## Transcript uploads

- The website and local browser interface can identify speaker roles. The file list shows what goes into the search.
- Use **Read all text** where available to include all speakers. Pasted text goes into the search as written.
- For a **Claude account export**, choose the ZIP with one `conversations.json` or that JSON file on its own.
- For **Claude Code**, choose a session JSONL file.
- For **Codex**, choose a rollout in JSONL or `.jsonl.zst`.
- For **T3**, choose a JSON or JSONL message export with `role` and `createdBy` on each message or in its payload.
- For **Antigravity Desktop**, choose `transcript_full.jsonl` from a direct session and confirm the format. For a session via T3, choose the T3 message export with author fields.
- Other inputs include plain text, Markdown, JSON or JSONL with speaker roles, and text with labels such as `User:` and `Assistant:`.
- The input cap is 16 MiB after encoding. The cap for an unpacked file is 64 MiB.
- The website opens `.zst` files in the browser. For the local interface, install `zstd` or decompress the file first.

## How matching works in the browser

- The web interface uses fixed matching settings. The command-line flags apply to searches run from the terminal.
- Words and phrases need two separate occurrences. The Words tab skips common grammar words and chat reactions such as `lol`.
- Catchphrases need two content words. The app checks the surroundings of short phrases and allows some spelling and word-ending variations.
- The app compares sentences or lines of at least eight words with three distinct content words. Long passages use windows of up to 64 words with 18 words of overlap.
- MiniLM compares passages by meaning. Each pair in a group needs a cosine similarity score of at least 0.70. A group needs two wordings at separate locations.

## Development

- Install the pinned runtimes with Mise. Run these commands from the repository folder.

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

- [`catchphrase/`](catchphrase/) holds the Python analysis, transcript readers, and local server.
- [`web/`](web/) holds the interface and browser worker.
- [`tests/`](tests/) holds automated tests and [invented upload samples](tests/fixtures/uploads/).
- [`scripts/`](scripts/) holds build and check scripts.
- [`licenses/`](licenses/) holds third-party notices.
