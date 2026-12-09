"""Check the stages sent by the local analysis server."""

import io
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from catchphrase.app_server import PROGRESS_TYPE, ReportHandler


class ReportProgressTests(unittest.TestCase):
    def test_stream_reports_model_embedding_and_scoring_separately(self):
        handler = ReportHandler.__new__(ReportHandler)
        handler.headers = {"Accept": PROGRESS_TYPE}
        handler.server = SimpleNamespace(analysis_options={"local_files_only": True})
        handler.send_headers = Mock()
        handler.wfile = io.BytesIO()

        with (
            patch("fastembed.TextEmbedding") as model,
            patch("catchphrase.semantic.monotonic", side_effect=[0, 0.5, 1, 1.1]),
        ):
            model.return_value.embed.side_effect = lambda texts: (
                np.ones(2, dtype=np.float32) for _ in texts
            )
            handler.send_report(
                [
                    {
                        "name": "sample.txt",
                        "text": "The first shadow falls across the empty courtyard at noon. "
                        "The second shadow reaches the top of the garden wall. "
                        "The third shadow disappears when the sun drops below the roof.",
                    }
                ]
            )

        *updates, final = [
            json.loads(line) for line in handler.wfile.getvalue().splitlines()
        ]
        self.assertEqual(
            updates,
            [
                {"stage": "reading"},
                {"stage": "phrases"},
                {"stage": "passages"},
                {"stage": "model"},
                {"stage": "embedding", "progress": {"completed": 0, "total": 3}},
                {"stage": "embedding", "progress": {"completed": 2, "total": 3}},
                {"stage": "embedding", "progress": {"completed": 3, "total": 3}},
                {"stage": "scoring"},
            ],
        )
        self.assertEqual(final["report"]["passages_compared"], 3)
        self.assertTrue(model.call_args.kwargs["local_files_only"])
