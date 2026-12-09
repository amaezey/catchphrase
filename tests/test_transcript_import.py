"""Check the upload adapter against distinct transcript structures."""

import base64
import io
import json
import unittest
import zipfile

from catchphrase.app_server import inspect_upload
from catchphrase.transcript_import import inspect_source


def jsonl(rows, name="transcript.jsonl"):
    return {"name": name, "text": "\n".join(json.dumps(row) for row in rows)}


def codex_response(*parts):
    return {
        "type": "response_item",
        "payload": {
            "type": "message",
            "role": "user",
            "content": [{"type": "input_text", "text": word} for word, _ in parts],
            "internal_chat_message_metadata_passthrough": {
                "content_item_metadata": [
                    {"provenance": {"type": author}} for _, author in parts
                ],
            },
        },
    }


class TranscriptImportTests(unittest.TestCase):
    def test_zip_uses_claude_sender_and_message_numbers(self):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as writer:
            writer.writestr(
                "export/conversations.json",
                json.dumps(
                    [
                        {
                            "chat_messages": [
                                {"sender": "assistant", "text": "One proposal."},
                                {"sender": "human", "text": "Can we make it smaller?"},
                            ]
                        },
                    ]
                ),
            )
        source = {
            "name": "download.zip",
            "data": base64.b64encode(archive.getvalue()).decode("ascii"),
        }
        parsed = inspect_source(source)
        self.assertEqual(parsed["format"], "claude-account")
        self.assertEqual(parsed["numbering"], "message")
        self.assertEqual(parsed["records"], [(2, "Can we make it smaller?")])
        self.assertEqual(parsed["skipped"], 1)
        self.assertNotIn("records", inspect_upload(source))

    def test_claude_code_discards_tool_blocks_and_meta_turns(self):
        row = {"type": "user", "sessionId": "fixture", "uuid": "fixture"}
        rows = [
            row
            | {
                "message": {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Keep this wording."},
                        {"type": "tool_result", "content": "A tool's output."},
                    ],
                }
            },
            row
            | {
                "isMeta": True,
                "message": {"role": "user", "content": "Injected context"},
            },
        ]
        parsed = inspect_source(jsonl(rows))
        self.assertEqual(parsed["format"], "claude-code")
        self.assertEqual(parsed["records"], [(1, "Keep this wording.")])
        self.assertEqual(parsed["skipped"], 1)

    def test_codex_discards_mirrors_and_filters_authorship_by_block(self):
        event = {
            "type": "event_msg",
            "payload": {"type": "user_message", "message": "A second look."},
        }
        rows = [
            {
                "type": "session_meta",
                "payload": {"id": "fixture", "originator": "codex_cli_rs"},
            },
            event,
            event,
            codex_response(("A second look.", "user")),
            codex_response(
                ("Pasted context wrapper", "system"), ("Add the footnote.", "user")
            ),
        ]
        parsed = inspect_source(jsonl(rows))
        self.assertEqual(parsed["format"], "codex")
        self.assertEqual(
            parsed["records"],
            [(2, "A second look."), (3, "A second look."), (5, "Add the footnote.")],
        )

    def test_t3_requires_role_and_creator(self):
        parsed = inspect_source(
            jsonl(
                [
                    {
                        "role": "user",
                        "createdBy": "user",
                        "text": "Keep the original title.",
                    },
                    {
                        "role": "user",
                        "createdBy": "agent",
                        "text": "Worker delivered the draft.",
                    },
                    {"role": "user", "text": "An unattributed row."},
                ]
            )
        )
        self.assertEqual(parsed["format"], "t3")
        self.assertEqual(parsed["records"], [(1, "Keep the original title.")])
        self.assertEqual(parsed["skipped"], 2)

    def test_antigravity_distinguishes_request_body_from_context_and_t3_relay(self):
        user = {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT"}
        relay = '[T3 Code: the agent in T3 thread "00000000-0000-4000-8000-000000000001" sent this message, not the user.]'
        source = jsonl(
            [
                user
                | {
                    "content": "<USER_REQUEST>Keep my words.</USER_REQUEST>Injected context."
                },
                user
                | {
                    "step_index": 1,
                    "content": f"<user_request>{relay}\nA worker's message.</user_request>",
                },
                {
                    "step_index": 2,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "content": "Assistant text.",
                },
            ],
            name="transcript_full.jsonl",
        )
        self.assertEqual(inspect_source(source)["status"], "choose")
        parsed = inspect_source(source | {"format": "antigravity"})
        self.assertEqual(parsed["records"], [(1, "Keep my words.")])
        self.assertEqual(parsed["skipped"], 2)

    def test_speaker_labels_require_a_choice(self):
        source = {
            "name": "dialogue.txt",
            "text": "User: Retain this.\nAssistant: Drop this.\n",
        }
        choice = inspect_source(source)
        self.assertEqual(choice["status"], "choose")
        self.assertEqual(
            {option["value"] for option in choice["options"]}, {"speaker-text", "text"}
        )
        parsed = inspect_source(source | {"format": "speaker-text"})
        self.assertEqual(parsed["records"], [(1, "Retain this.")])


if __name__ == "__main__":
    unittest.main()
