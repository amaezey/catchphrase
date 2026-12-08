# Catchphrase upload samples

Open Catchphrase and choose one numbered file from [test-uploads](test-uploads/). Select a format when the app asks, then analyze the text. Search for **copper lantern audit**. It should appear twice. The examples use invented text.

For transcripts, check that **violet turnip protocol** stays out of the results. It appears in agent messages, relays, or added context. In the speaker-labeled text sample, choose **Keep user messages**. Choose **Read all text (all speakers)** to include every line and see the decoy appear.

## Expected upload results

| File | Format or choice | Kept | Skipped |
| --- | --- | ---: | ---: |
| `01-plain.txt` | Plain text | 1 | 0 |
| `02-markdown.md` | Plain text | 1 | 0 |
| `03-markdown.markdown` | Plain text | 1 | 0 |
| `04-speaker-labels.txt` | Keep user messages | 2 | 1 |
| `05-speaker-roles.json` | JSON with speaker roles | 2 | 1 |
| `06-speaker-roles.jsonl` | JSON with speaker roles | 2 | 1 |
| `07-speaker-roles.ndjson` | JSON with speaker roles | 2 | 1 |
| `08-prepared-text.jsonl` | Prepared text records | 2 | 0 |
| `09-claude-account.json` | Claude account export | 2 | 1 |
| `10-claude-account.zip` | Claude account export | 2 | 1 |
| `11-claude-code.jsonl` | Claude Code log | 2 | 2 |
| `12-codex-rollout.jsonl` | Codex rollout | 2 | 3 |
| `13-codex-rollout.jsonl.zst` | Codex rollout | 2 | 3 |
| `14-t3-messages.json` | T3 message export | 2 | 2 |
| `15-t3-messages.jsonl` | T3 message export | 2 | 2 |
| `16-antigravity-transcript.jsonl` | Confirm direct Antigravity session | 2 | 2 |
| `17-ambiguous-formats.jsonl` | Choose Claude Code log | 2 | 2 |
| `17-ambiguous-formats.jsonl` | Choose Codex rollout | 2 | 3 |
