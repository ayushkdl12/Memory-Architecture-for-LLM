import json
import unittest
from evaluation.v2.pilot import DATA, prepare, read


class PilotTest(unittest.TestCase):
    def test_frozen_contexts(self):
        rows = [json.loads(line) for line in DATA.read_bytes().splitlines()]
        self.assertEqual(len(rows), 6)
        for row in rows:
            arms = prepare(row)
            self.assertIn(row["expected"], arms["v2_single_slot"])
            self.assertNotIn(row["stale"], arms["v2_single_slot"])
            row.update(expected="changed", stale="changed")
            self.assertEqual(arms, prepare(row))

    def test_unsupported_quote(self):
        row = json.loads(DATA.read_bytes().splitlines()[0])
        row["active"] = []
        with self.assertRaises(ValueError):
            prepare(row)

    def test_incomplete(self):
        for reason, answer in [("length", "cut"), ("stop", "<think>private")]:
            with self.assertRaises(RuntimeError):
                read("fake", "q", "ctx", lambda *_: dict(
                    done=True, done_reason=reason, response=answer))

    def test_ignore_separate_thinking(self):
        response = read("fake", "q", "ctx", lambda *_: dict(
            done=True, done_reason="stop", thinking="private", response="ok"))
        self.assertEqual(response["answer"], "ok")
        self.assertNotIn("thinking", response)
