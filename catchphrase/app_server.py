"""Serve Recurring Text on this computer."""

import argparse
import json
import sys
import traceback
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

from .report import build_report, matching_settings, source_excerpt
from .transcript_import import inspect_upload

APP_DIR = Path(__file__).resolve().parent.parent / "web"
MAX_REQUEST_BYTES = 16 * 1024 * 1024
PROGRESS_TYPE = "application/x-ndjson"
ASSETS = {
    "/": ("app.html", "text/html; charset=utf-8"),
    "/vendor/pico-2.1.1.min.css": (
        "vendor/pico-2.1.1.min.css",
        "text/css; charset=utf-8",
    ),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}


def valid_source(source):
    if not isinstance(source, dict) or not isinstance(source.get("name"), str):
        return False
    content_keys = {"text", "data"} & source.keys()
    return (
        len(content_keys) == 1
        and all(isinstance(source[key], str) for key in content_keys)
        and ("format" not in source or isinstance(source["format"], str))
    )


class ReportStreamClosed(Exception):
    """The client stopped reading an analysis in progress."""


class ReportServer(ThreadingHTTPServer):
    def __init__(self, args):
        super().__init__(("127.0.0.1", args.port), ReportHandler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = f"http://{self.host}"
        self.analysis_options = {
            "model_path": args.model_path,
            "model_cache": args.model_cache,
            "local_files_only": args.local_files_only,
        }
        self.analysis_lock = Lock()


class ReportHandler(BaseHTTPRequestHandler):
    def log_request(self, *args):
        pass

    def send_headers(self, status, content_type, content_length=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if content_length is None:
            self.close_connection = True
            self.send_header("Connection", "close")
        else:
            self.send_header("Content-Length", str(content_length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        )
        self.end_headers()

    def respond(self, status, content_type, data):
        try:
            self.send_headers(status, content_type, len(data))
            self.wfile.write(data)
        except ConnectionError:
            pass

    def send_json(self, status, value):
        data = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.respond(status, "application/json; charset=utf-8", data)

    def fail(self, status, message):
        self.send_json(status, {"error": message})

    def send_event(self, value):
        data = json.dumps(value, ensure_ascii=False).encode("utf-8")
        try:
            self.wfile.write(data + b"\n")
        except ConnectionError as error:
            raise ReportStreamClosed from error

    def send_stage(self, stage):
        self.send_event({"stage": stage})

    def send_embedding_progress(self, completed, total):
        self.send_event(
            {"stage": "embedding", "progress": {"completed": completed, "total": total}}
        )

    def send_report(self, sources):
        stream = self.headers.get("Accept") == PROGRESS_TYPE
        options = self.server.analysis_options
        if stream:
            self.send_headers(HTTPStatus.OK, f"{PROGRESS_TYPE}; charset=utf-8")
            options = {
                **options,
                "progress": self.send_stage,
                "embedding_progress": self.send_embedding_progress,
            }
        try:
            report = build_report(sources, **options)
        except (TypeError, ValueError) as error:
            status, payload = HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(error)}
        except (ImportError, OSError, RuntimeError):
            traceback.print_exc()
            status = HTTPStatus.INTERNAL_SERVER_ERROR
            payload = {
                "error": "Analysis stopped. The first run needs to download a language model. Check your connection and try again.",
            }
        else:
            status, payload = HTTPStatus.OK, {"report": report} if stream else report
        if stream:
            self.send_event(payload)
        else:
            self.send_json(status, payload)

    def do_GET(self):
        if self.headers.get("Host") != self.server.host:
            self.fail(
                HTTPStatus.FORBIDDEN,
                "Open the local app at the address shown when it starts.",
            )
            return
        if self.path == "/api/settings":
            self.send_json(HTTPStatus.OK, matching_settings())
            return
        asset = ASSETS.get(self.path)
        if asset is None:
            self.fail(HTTPStatus.NOT_FOUND, "This page could not be found.")
            return
        name, content_type = asset
        self.respond(HTTPStatus.OK, content_type, (APP_DIR / name).read_bytes())

    def do_POST(self):
        if self.headers.get("Host") != self.server.host or self.headers.get(
            "Origin"
        ) not in (None, self.server.origin):
            self.fail(HTTPStatus.FORBIDDEN, "Submit text from the local app.")
            return
        if self.path not in {"/api/inspect", "/api/analyze", "/api/source"}:
            self.fail(HTTPStatus.NOT_FOUND, "This page could not be found.")
            return
        if self.headers.get_content_type() != "application/json":
            self.fail(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Submit text as JSON.")
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        if not 0 < size <= MAX_REQUEST_BYTES:
            self.fail(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Submit up to 16 MB at a time."
            )
            return
        try:
            submission = json.loads(self.rfile.read(size))
        except (UnicodeError, ValueError, RecursionError):
            self.fail(HTTPStatus.BAD_REQUEST, "The submitted text could not be read.")
            return
        sources = submission.get("sources") if isinstance(submission, dict) else None
        if (
            not isinstance(sources, list)
            or not sources
            or not all(valid_source(source) for source in sources)
        ):
            self.fail(HTTPStatus.BAD_REQUEST, "Paste or choose a text file to analyze.")
            return
        if self.path == "/api/inspect":
            self.send_json(
                HTTPStatus.OK,
                {"sources": [inspect_upload(source) for source in sources]},
            )
            return
        if self.path == "/api/source":
            if len(sources) != 1:
                self.fail(
                    HTTPStatus.BAD_REQUEST, "Choose one input to view its source."
                )
                return
            try:
                excerpt = source_excerpt(sources[0], submission.get("reference"))
            except ValueError as error:
                self.fail(HTTPStatus.UNPROCESSABLE_ENTITY, str(error))
            else:
                self.send_json(HTTPStatus.OK, excerpt)
            return
        if not self.server.analysis_lock.acquire(blocking=False):
            self.fail(
                HTTPStatus.CONFLICT,
                "An analysis is already running. Try again when it finishes.",
            )
            return
        try:
            self.send_report(sources)
        except (ConnectionError, ReportStreamClosed):
            pass
        finally:
            self.server.analysis_lock.release()


def default_cache():
    location = "Library/Caches" if sys.platform == "darwin" else ".cache"
    return Path.home() / location / "RecurringText"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="local port, chosen automatically by default",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="print the address without opening a tab",
    )
    parser.add_argument("--model-cache", type=Path, default=default_cache())
    parser.add_argument(
        "--model-path", type=Path, help="use a specific local model directory"
    )
    parser.add_argument("--local-files-only", action="store_true")
    args = parser.parse_args(argv)
    if args.model_path is not None and not args.model_path.is_dir():
        parser.error("--model-path must point to a local model directory")
    with ReportServer(args) as server:
        print(f"Recurring Text is open at {server.origin}", flush=True)
        if not args.no_browser:
            webbrowser.open(server.origin)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
