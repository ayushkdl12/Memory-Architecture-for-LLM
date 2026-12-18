import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from evaluation.v2.paired_report import ARMS, CASES, score


class ReportTests(TestCase):
    def test_reject_invalid_runs_and_recompute_counts(self):
        data = CASES.read_bytes()
        rows = []
        for key, old, new, question, target, stale in json.loads(data):
            results = {arm: dict(answer=target, correct=True, context="", injected=False,
                                 stale_mentioned=False, raw_ranked=[]) for arm in ARMS}
            rows.append(dict(id=key, turns=[old, new], question=question,
                             cases_sha256=hashlib.sha256(data).hexdigest(), results=results))
        with TemporaryDirectory() as d:
            path = Path(d)/"input.jsonl"
            def run(items):
                path.write_text("\n".join(map(json.dumps, items)), encoding="utf8")
                return score(path)
            self.assertEqual(run(rows)["S6"]["correct"], len(rows))
            for invalid in (rows[:-1], rows + [rows[0]]):
                with self.assertRaises(ValueError):
                    run(invalid)
            rows[0]["results"]["S5"]["answer"] = "Unknown"
            with self.assertRaisesRegex(ValueError, "score mismatch"):
                run(rows)
