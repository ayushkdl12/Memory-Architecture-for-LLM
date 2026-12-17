import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from evaluation.v2.status import check


class StatusTest(unittest.TestCase):
    def test_completion_requires_every_pair_once(self):
        header = dict(data_sha256="hash", model=dict(digest="abc"))
        row = dict(case="1", arm="vector", finish="stop", answer="ok")
        end = dict(complete=True)
        with TemporaryDirectory() as root:
            path = Path(root) / "pilot-fake.jsonl"
            for rows, expected in [([row], "partial"), ([row, end], "complete"),
                                   ([end], "invalid"), ([row, row, end], "invalid"),
                                   ([row, end, row], "invalid")]:
                path.write_text("\n".join(map(json.dumps, [header, *rows])), encoding="utf8")
                self.assertEqual(check(path, {("1", "vector")}, "hash"), expected)
