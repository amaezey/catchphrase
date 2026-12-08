"""Detect structured transcript formats and keep attributable user text."""

import base64
import binascii
import io
import json
import re
import shutil
import subprocess
import sys
import zipfile
from collections import Counter
from pathlib import PurePosixPath
from threading import Thread

MAX_UNPACKED_BYTES = 64 * 1024 * 1024
LABELS = {
    "claude-account": "Claude account export",
    "claude-code": "Claude Code log",
    "codex": "Codex rollout",
    "t3": "T3 message export",
    "antigravity": "Antigravity transcript",
    "role-json": "JSON with speaker roles",
    "prepared": "Prepared text records",
    "speaker-text": "Text with speaker labels",
    "text": "Plain text",
}
HUMAN_ROLES = {"human", "user"}
SPEAKER_ROLES = HUMAN_ROLES | {
    "assistant",
    "agent",
    "system",
    "developer",
    "tool",
    "bot",
}
JSON_LINES = {".jsonl", ".ndjson"}
IMPORT_FIELDS = (
    "name",
    "format",
    "label",
    "status",
    "kept",
    "skipped",
    "detected",
    "options",
    "message",
)
CONTEXT_BLOCK = re.compile(
    r"<(system-reminder|user-prompt-submit-hook|command-name|command-message|"
    r"local-command-stdout|local-command-caveat|ide_opened_file|task-notification|"
    r"environment_context|workspace-context|pasted_content)\b[^>]*>.*?</\1\s*>",
    flags=re.IGNORECASE | re.DOTALL,
)
COMMAND_ARGS = re.compile(r"</?command-args\b[^>]*>", flags=re.IGNORECASE)
GENERATED_PREFIXES = (
    "[Artifact comment sent to Claude]",
    "[User attached ",
    "[Request interrupted",
    "<external_codex_apps_",
)
SPEAKER_LINE = re.compile(
    r"^[ \t]*(?:#{1,6}[ \t]+)?(?:\*\*)?"
    r"(?:(user|human|assistant|agent|system|developer|tool|bot)[ \t]*:"
    r"|\[(user|human|assistant|agent|system|developer|tool|bot)\])"
    r"(?:\*\*)?[ \t]*(.*)$",
    flags=re.IGNORECASE,
)
USER_REQUEST = re.compile(
    r"<user_request>(.*?)</user_request>", re.IGNORECASE | re.DOTALL
)
T3_RELAY = re.compile(
    r'\[T3 Code: the agent in T3 thread "[0-9a-f-]{36}" sent this message, not the user\.\]',
    re.IGNORECASE,
)


def fields(value):
    return value if isinstance(value, dict) else {}


def items(value):
    return value if isinstance(value, list) else []


def role(value):
    return value.casefold().strip() if isinstance(value, str) else ""


def clean_message(text):
    if not isinstance(text, str):
        return ""
    text = COMMAND_ARGS.sub("", CONTEXT_BLOCK.sub("\n", text)).strip()
    return "" if text.startswith(GENERATED_PREFIXES) else text


def message_text(message):
    content = message.get("content")
    if isinstance(content, list):
        return clean_message(
            "\n".join(
                block["text"]
                for block in content
                if isinstance(block, dict)
                and block.get("type") in {"text", "input_text"}
                and isinstance(block.get("text"), str)
            )
        )
    if isinstance(content, str):
        return clean_message(content)
    return clean_message(message.get("text"))


def claude_account(rows):
    index = 0
    for _, chat in rows:
        for item in items(fields(chat).get("chat_messages")):
            index += 1
            message = fields(item)
            yield (
                index,
                message_text(message)
                if role(message.get("sender")) in HUMAN_ROLES
                else "",
            )


def claude_code(rows):
    for number, row in rows:
        row = fields(row)
        message = fields(row.get("message"))
        if row.get("type") not in {"user", "assistant"} or not message:
            continue
        human = row["type"] == "user" and role(message.get("role")) == "user"
        internal = any(
            row.get(key) or message.get(key)
            for key in ("isMeta", "isSidechain", "isSynthetic")
        )
        yield number, message_text(message) if human and not internal else ""


def codex_content(payload):
    content = items(payload.get("content"))
    metadata = fields(payload.get("internal_chat_message_metadata_passthrough"))
    annotations = items(metadata.get("content_item_metadata"))
    if len(content) != len(annotations):
        return ""
    authored = [
        part
        for part, annotation in zip(content, annotations, strict=True)
        if fields(fields(annotation).get("provenance")).get("type") == "user"
    ]
    return message_text({"content": authored})


def codex(rows):
    events, responses = {}, {}
    subagent = False
    for number, row in rows:
        row = fields(row)
        payload = fields(row.get("payload"))
        event_type = payload.get("type")
        if row.get("type") == "session_meta":
            subagent = "subagent" in str(payload.get("source", "")).casefold()
        elif row.get("type") == "event_msg" and event_type == "user_message":
            events[number] = "" if subagent else clean_message(payload.get("message"))
        elif row.get("type") == "response_item" and event_type == "message":
            responses[number] = (
                codex_content(payload)
                if not subagent and payload.get("role") == "user"
                else ""
            )

    # The same input may appear in both streams. Match within this file once
    # per event so two genuine submissions with identical text both survive.
    mirrors = Counter(" ".join(text.split()) for text in events.values() if text)
    for number, text in responses.items():
        key = " ".join(text.split())
        if mirrors[key]:
            responses[number] = ""
            mirrors[key] -= 1
    yield from sorted((events | responses).items())


def t3_payload(row):
    payload = row.get("payload_json", row.get("payload"))
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except (ValueError, RecursionError):
            payload = None
    return fields(payload)


def t3(rows):
    for number, row in rows:
        row = fields(row)
        payload = t3_payload(row)
        author = row.get("createdBy", payload.get("createdBy"))
        sender = role(row.get("role", payload.get("role")))
        internal = any(
            row.get(key) or payload.get(key)
            for key in ("delegatedCompletion", "notification")
        )
        text = clean_message(row.get("text", payload.get("text")))
        yield (
            number,
            text if sender == "user" and author == "user" and not internal else "",
        )


def antigravity(rows):
    for number, row in rows:
        row = fields(row)
        content = row.get("content")
        if (
            row.get("source") == "USER_EXPLICIT"
            and row.get("type") == "USER_INPUT"
            and isinstance(content, str)
        ):
            wrapped = USER_REQUEST.search(content)
            text = wrapped[1] if wrapped else content
            yield number, "" if T3_RELAY.search(text[:256]) else clean_message(text)
        else:
            yield number, ""


def speaker(row):
    return role(
        row.get("role") or row.get("sender") or fields(row.get("author")).get("role")
    )


def role_json(rows):
    for number, row in rows:
        row = fields(row)
        text = message_text(row) or clean_message(row.get("clean"))
        yield number, text if speaker(row) in HUMAN_ROLES else ""


def prepared(rows):
    for number, row in rows:
        if isinstance(row, str):
            yield number, row
        else:
            text = fields(row).get("text", fields(row).get("clean"))
            yield number, text if isinstance(text, str) else ""


PARSERS = {
    "claude-account": claude_account,
    "claude-code": claude_code,
    "codex": codex,
    "t3": t3,
    "antigravity": antigravity,
    "role-json": role_json,
    "prepared": prepared,
}


def plain_actors(text):
    current = None
    for number, line in enumerate(text.splitlines(), 1):
        match = SPEAKER_LINE.match(line)
        if match:
            if current:
                start, author, lines = current
                yield start, "\n".join(lines) if author in HUMAN_ROLES else ""
            current = number, (match[1] or match[2]).casefold(), [match[3]]
        elif current:
            current[2].append(line)
    if current:
        start, author, lines = current
        yield start, "\n".join(lines) if author in HUMAN_ROLES else ""


def signatures(rows):
    native, generic, uncertain_authorship, has_prose = set(), False, False, False
    for _, raw in rows:
        row = fields(raw)
        kind, payload = row.get("type"), fields(row.get("payload"))
        message = fields(row.get("message"))
        if isinstance(row.get("chat_messages"), list):
            native.add("claude-account")
        if (
            isinstance(row.get("sessionId"), str)
            and kind in {"user", "assistant"}
            and message.get("role") == kind
        ):
            native.add("claude-code")
        if (
            kind == "session_meta"
            and "id" in payload
            or kind == "event_msg"
            and payload.get("type") == "user_message"
            or kind == "response_item"
            and "internal_chat_message_metadata_passthrough" in payload
        ):
            native.add("codex")
        if "createdBy" in row or "createdBy" in t3_payload(row):
            native.add("t3")
        if (
            isinstance(row.get("step_index"), int)
            and row.get("source") in {"USER_EXPLICIT", "MODEL", "SYSTEM"}
            and isinstance(kind, str)
        ):
            native.add("antigravity")
        generic |= speaker(row) in SPEAKER_ROLES
        uncertain_authorship |= any(key in row for key in ("role", "sender", "author"))
        has_prose |= isinstance(raw, str) or isinstance(
            row.get("text", row.get("clean")), str
        )
    if native:
        return [name for name in LABELS if name in native]
    if generic:
        return ["role-json"]
    return ["prepared"] if has_prose and not uncertain_authorship else []


def json_rows(text, line_oriented):
    if line_oriented:
        rows = []
        for number, line in enumerate(text.split("\n"), 1):
            if line.strip():
                try:
                    rows.append((number, json.loads(line)))
                except json.JSONDecodeError as error:
                    raise ValueError(
                        f"Invalid JSON on line {number}. {error.msg}."
                    ) from error
        return rows, "line"
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Invalid JSON on line {error.lineno}. {error.msg}."
        ) from error
    if isinstance(document, dict):
        document = next(
            (
                document[key]
                for key in ("messages", "conversations", "rows")
                if isinstance(document.get(key), list)
            ),
            [document],
        )
    return list(
        enumerate(document if isinstance(document, list) else [document], 1)
    ), "message"


def write_pipe(pipe, data):
    with pipe:
        try:
            pipe.write(data)
        except BrokenPipeError:
            pass


def unpack_zstd(data):
    if sys.platform == "emscripten":
        from zstandard import ZstdDecompressor, ZstdError

        try:
            with ZstdDecompressor(
                max_window_size=MAX_UNPACKED_BYTES // 1024
            ).stream_reader(data, read_across_frames=True) as reader:
                expanded = reader.read(MAX_UNPACKED_BYTES + 1)
        except ZstdError as error:
            raise ValueError("The Zstandard file could not be decompressed.") from error
        if len(expanded) > MAX_UNPACKED_BYTES:
            raise ValueError(
                "The decompressed file exceeds 64 MB. Upload a smaller export."
            )
        return expanded

    decoder = shutil.which("zstd")
    if not decoder:
        raise ValueError(
            "This computer needs zstd to open the file. You can also upload the decompressed JSONL."
        )
    with subprocess.Popen(
        [decoder, "-qdc", "--"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as process:
        writer = Thread(target=write_pipe, args=(process.stdin, data), daemon=True)
        writer.start()
        expanded = process.stdout.read(MAX_UNPACKED_BYTES + 1)
        if len(expanded) > MAX_UNPACKED_BYTES:
            process.kill()
        status = process.wait()
        writer.join()
    if len(expanded) > MAX_UNPACKED_BYTES:
        raise ValueError(
            "The decompressed file exceeds 64 MB. Upload a smaller export."
        )
    if status:
        raise ValueError("The Zstandard file could not be decompressed.")
    return expanded


def unpack_zip(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        matches = [
            entry
            for entry in archive.infolist()
            if not entry.is_dir()
            and PurePosixPath(entry.filename).name.casefold() == "conversations.json"
        ]
        if len(matches) != 1:
            raise ValueError(
                "Choose an archive with one conversations.json file, or upload that JSON file directly."
            )
        info = matches[0]
        if info.file_size > MAX_UNPACKED_BYTES:
            raise ValueError(
                "The decompressed file exceeds 64 MB. Upload a smaller export."
            )
        with archive.open(info) as entry:
            return entry.read(MAX_UNPACKED_BYTES + 1)


def decode_source(source, name):
    if "data" not in source:
        return source.get("text", ""), None
    data = base64.b64decode(source["data"], validate=True)
    if data.startswith(b"SQLite format 3\x00"):
        raise ValueError(
            "Upload a T3 message export with speaker metadata. The native SQLite database needs a separate local import."
        )
    suffix = PurePosixPath(name).suffix.casefold()
    if data.startswith(b"\x28\xb5\x2f\xfd") or suffix == ".zst":
        data = unpack_zstd(data)
        suffix = ".jsonl"
    elif data.startswith(b"PK\x03\x04") or suffix == ".zip":
        data = unpack_zip(data)
        suffix = ".json"
    if len(data) > MAX_UNPACKED_BYTES:
        raise ValueError("The decoded file exceeds 64 MB. Upload a smaller export.")
    try:
        return data.decode("utf-8-sig"), suffix
    except UnicodeDecodeError as error:
        raise ValueError(
            "The file is not UTF-8 text or a supported transcript archive."
        ) from error


def parsed(result, fmt, rows, numbering):
    records, skipped = [], 0
    for number, text in rows:
        if text and text.strip():
            records.append((number, text))
        else:
            skipped += 1
    return result | {
        "format": fmt,
        "label": LABELS[fmt],
        "status": "ready",
        "kept": len(records),
        "skipped": skipped,
        "records": records,
        "numbering": numbering,
    }


def with_formats(result, detected):
    choices = {
        "text": "Read all text (all speakers)",
        "speaker-text": "Keep user messages",
        "antigravity": "Direct Antigravity session",
    }
    # A bridged Antigravity export needs attributable messages from T3.
    options = (
        detected
        if "antigravity" in detected
        else list(dict.fromkeys([*detected, "text"]))
    )
    return result | {
        "detected": [{"value": fmt, "label": LABELS[fmt]} for fmt in detected],
        "options": [
            {"value": fmt, "label": choices.get(fmt, LABELS[fmt])} for fmt in options
        ],
    }


def choose(result, message):
    return result | {"status": "choose", "message": message}


def inspect_upload(source):
    info = inspect_source(source)
    return {key: info[key] for key in IMPORT_FIELDS if key in info}


def inspect_source(source):
    """Return a format decision and what can be attributed from this upload."""
    name = source.get("name", "Upload")
    result = {
        "name": name,
        "format": None,
        "label": None,
        "kept": 0,
        "skipped": 0,
        "records": [],
    }
    manual = source.get("format")
    try:
        if manual is not None and manual not in LABELS:
            raise ValueError("Choose a supported transcript format.")
        text, decoded_suffix = decode_source(source, name)
        text = text.removeprefix("\ufeff")
        suffix = decoded_suffix or PurePosixPath(name).suffix.casefold()
        if manual is None:
            result = with_formats(result, [])
        if manual == "text":
            return parsed(result, "text", [(None, text)] if text.strip() else [], None)
        if manual == "speaker-text":
            return parsed(result, manual, plain_actors(text), "line")
        if (
            suffix in JSON_LINES | {".json"}
            or manual in PARSERS
            or text.lstrip().startswith(("{", "["))
        ):
            try:
                rows, numbering = json_rows(text, suffix in JSON_LINES)
            except ValueError:
                if suffix in JSON_LINES | {".json"} or manual in PARSERS:
                    raise
                first_line = next(
                    (line for line in text.split("\n") if line.strip()), ""
                )
                try:
                    first_rows, _ = json_rows(first_line, True)
                except ValueError:
                    rows = None
                else:
                    rows, numbering = (
                        json_rows(text, True)
                        if signatures(first_rows)
                        else (None, None)
                    )
            if rows is not None:
                formats = signatures(rows)
                if manual is None:
                    result = with_formats(result, formats)
                if manual in formats:
                    formats = [manual]
                elif manual in PARSERS:
                    raise ValueError(f"The records do not match {LABELS[manual]}.")
                if len(formats) == 1:
                    fmt = formats[0]
                    if fmt == "antigravity" and manual is None:
                        return choose(
                            result,
                            "Is this a direct Antigravity session? For a T3 bridge log, upload a T3 message export with authorship fields.",
                        )
                    return parsed(
                        result,
                        fmt,
                        PARSERS[fmt](rows),
                        "message" if fmt == "claude-account" else numbering,
                    )
                if formats:
                    return choose(
                        result,
                        "This file matches more than one transcript format. Choose a format or split the upload into separate files.",
                    )
                return choose(
                    result,
                    "The JSON lacks recognized speaker or text fields. Upload a structured export or confirm that all text is yours.",
                )
        if any(SPEAKER_LINE.match(line) for line in text.splitlines()):
            return choose(
                with_formats(result, ["speaker-text"]),
                "This file contains speaker labels. Choose how to read it.",
            )
        if manual is None:
            result = with_formats(result, ["text"])
        return parsed(result, "text", [(None, text)] if text.strip() else [], None)
    except (
        ValueError,
        TypeError,
        OSError,
        RecursionError,
        RuntimeError,
        binascii.Error,
        zipfile.BadZipFile,
    ) as error:
        return result | {"status": "error", "message": str(error)}
