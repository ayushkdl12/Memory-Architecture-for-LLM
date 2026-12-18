import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from evaluation.v2.compare import matched, report
from evaluation.v2.pilot import DATA, OPTIONS, prepare


class CompareTest(unittest.TestCase):
    def test_only_matched_cases_and_mixed_mentions(self):
        cases = [dict(id=i, expected="new", stale="old") for i in range(2)]
        rows = [dict(case=0, arm="a", answer="NEW and old"),
                dict(case=0, arm="b", answer="new"), dict(case=1, arm="a", answer="new")]
        self.assertEqual(matched(cases, rows, ["a", "b"]), (1, {"a": [0, 1], "b": [1, 0]}))

    def test_retries_not_pooled_and_revisions_filtered(self):
        data = DATA.read_bytes()
        cases = [json.loads(line) for line in data.splitlines()]
        header = dict(commit="1234567", options=OPTIONS, version="1",
                      model=dict(tag="local", digest="abc"), data_sha256=hashlib.sha256(data).hexdigest())
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            for i, case in enumerate(cases[:2]):
                rows = [dict(case=case["id"], arm=a, answer="unknown", finish="stop")
                        for a in prepare(case)]
                (root / f"pilot-{i}.jsonl").write_text(
                    "\n".join(map(json.dumps, [header, *rows])), encoding="utf8")
            self.assertEqual(list(report(root, data, "abcdef0")), [])
            result, = report(root, data, "1234567")
            self.assertEqual(result["matched"], 1)
            self.assertFalse(result["complete"])

    def test_source_selected_from_provenance_without_labels(self):
        from evaluation.v2.source_check import presentations
        for line in DATA.read_bytes().splitlines():
            case = json.loads(line)
            case.pop("expected")
            case.pop("stale")
            original, source = presentations(case)
            record = json.loads(original[1])
            self.assertIn(record[-1], source[1])
            self.assertIn(record[-2], source[1])
