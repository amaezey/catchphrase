# Catchphrase

Catchphrase finds words, phrases and ideas you repeat in AI chats. A script separates your messages from agent replies and searches what you said.

Open [Catchphrase](https://billiemaekennedy.com/catchphrase) in your browser.

## Privacy

The website processes files and pasted text in your browser. Your files and text stay on your device.

The first search downloads about 90 MB of model weights.

## How it works

1. The script checks the file structure and speaker fields to identify supported transcript formats. By default, it searches only user messages and skips agent replies. It searches plain files and pasted text in full.
2. A word or phrase needs at least two separate occurrences across the inputs. Catchphrases need two or more words apart from common connectors, pronouns and filler. Short phrases need varied surroundings, and two-word phrases must often occur as a pair. The script can match different English word endings and some spelling variants.
3. The passage search starts from sentences or lines of at least eight words, including three distinct content words. Long excerpts use windows of up to 64 words with 18 words of overlap. MiniLM encodes each passage as a vector. Every pair in a group needs a cosine similarity score of at least 0.70. A group needs two different word sequences at separate, non-overlapping locations.

## Run on your computer

On macOS, open `Recurring Text.command` in Finder. The launcher opens the app in your browser. Paste text or choose files, then select **Find catchphrases**. The report opens in the same page.

Analysis runs on your computer. The first run may download model files. Close the launcher's Terminal window when you finish.

You can also open the app from this directory.

```sh
uv run --locked --script recurring_text.py --app
```

## Upload a transcript

Each file row shows the detected format and the counts of kept and skipped messages. Use the format picker to change how the script reads a file.

| Source | File to choose |
|---|---|
| Claude account export | The archive that contains `conversations.json`, or that JSON file on its own |
| Claude Code | A session JSONL log |
| Codex | A rollout in JSONL or `.jsonl.zst` format. Compressed rollouts use `zstd` on your computer. |
| T3 | A JSON or JSONL message export that includes both `role` and `createdBy`, directly or in the message payload |
| Antigravity Desktop | A `transcript_full.jsonl` file from a direct session |
| Other sources | JSON or JSONL with speaker roles, or text with lines such as `User:` and `Assistant:` |

Choose a format from the upload row when prompted. Antigravity Desktop and T3's Antigravity bridge use the same log structure. Confirm a direct session for a desktop upload. For T3 sessions, use a T3 export with author fields. The app keeps all ordinary text you paste. In a text file without speaker labels, the app keeps the full text.

The file and text limit is 16 MiB, including any encoding for archives. A decompressed transcript can be up to 64 MiB. For T3, choose a scoped message export. The full application database uses a separate storage format.

## Develop

Install the pinned runtimes with Mise. Run the setup commands from the project folder.

```sh
npm ci
vale sync
uv sync --locked --script recurring_text.py
git config core.hooksPath .githooks
```

Run `npm run dev` for the desktop version at `http://127.0.0.1:52515`. Run `npm run build:web` to build the browser version in `dist/web`.

Run `npm test`, `npm run typecheck`, `npm run lint` and `npm run lint:prose` before pushing. The [upload samples](test-uploads.md) use invented text.

## Run the analysis from the terminal

Use `uv` with Python 3.13. Run this command from the tool directory. Choose a new folder for each run.

```sh
uv run --locked --script recurring_text.py notes.txt --output notes-results
```

Pass two or more files to analyze them together. Files ending in `.jsonl` or `.ndjson` use one JSON object per line. Each object needs a string in the `text` field. For a different field, pass `--text-key` with its name.

```sh
uv run --locked --script recurring_text.py essay.txt chats.jsonl \
  --output combined-results
```

Use `-` to read standard input. For JSONL from standard input or a file with a different extension, set `--input-format jsonl`. Export transcripts to plain text or JSONL before running this tool. Pick the speaker's messages you want to analyze when preparing the export.

## Search settings

- **Units.** A text file or JSONL record is one unit by default. Repeats can occur within or across units. Use `--unit sentence` or `--unit paragraph` to keep wording matches inside those boundaries.
- **Wording.** The exact pass folds case and normalizes Unicode. The normalized pass also stems inflections and learns typo candidates from the input. To merge a typo, the tool looks for a close spelling that occurs at least twice as often and shares an initial letter and a neighboring word. If the best matches tie, it keeps the original. Use `--stem-language` to choose a supported language or `none`, and `--typo-edits 0` to turn typo matching off. Set `--min-words`, `--max-words`, or `--min-phrase-occurrences` as needed. The search has no default limit on phrase length.
- **Meaning.** The tool makes passages from sentences and overlapping windows. Every pair of distinct passages gets a similarity score. Each pair of wordings in a candidate family must meet the threshold. Groups use an actual passage as their label. Similarity can group related topics or opposite claims, so check the source passages before treating a family as one idea.
- **Model.** The default model works best on English. Choose a different FastEmbed model with `--model`. The first model run may download weights. Embedding and scoring run locally. Set `--window-words` and `--overlap-words` to suit the model's token limit. Use `--mode lexical` to skip the model. For scripts without spaces between words, supply pre-segmented text when you need word-level matches.

Use `--help` for all settings. Semantic scoring takes more time as the number of distinct passages grows. The tool scores in blocks and keeps the pairs at or above the threshold. Lowering the threshold can increase the number of pairs it keeps.

## Read the results

| File | Contents |
|---|---|
| `summary.json` | Counts, highlights, settings, and input and code hashes. `--preview` sets the number of highlights and leaves the full results intact. |
| `exact.jsonl`, `normalized.jsonl` | Every repeated phrase at the selected settings, with original forms and offsets. Counts include overlapping occurrences. |
| `semantic_families.jsonl` | Candidate groups, representative passages, and non-overlapping evidence spans. |
| `semantic_pairs.jsonl` | Every qualifying pair, including distinct pairs that the grouping leaves apart. A pair with the same ID on both sides records a repeat at two separate locations. |
| `passages.jsonl` | Passage IDs, passage text, and source spans. |
| `units.jsonl` | Source file index, record number, and offsets for each unit. JSONL record numbers are physical line numbers. |

Each match uses zero-based character offsets into its unit. The end offset is exclusive. Add the unit's `start` offset to locate the match in the original file text or decoded JSONL field. Escapes in the raw JSONL line can change its byte positions.

## Reproduce a run

Keep the original inputs, this tool and its lockfile, and the files for the embedding model you used. Set `--model-path` to that model's local directory and add `--local-files-only` to run without fetching weights. The summary records hashes for an explicitly supplied model directory. Keep the same model, scan settings, and software environment when comparing runs. Scores close to the threshold can vary across hardware.
