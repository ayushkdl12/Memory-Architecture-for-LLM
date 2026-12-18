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

    def test_direct_mode_separates_reasoning_and_length_failures(self):
        def api(path, body):
            self.assertIs(body["think"], False)
            return dict(response="partial", done=True, done_reason="length")
        with self.assertRaisesRegex(RuntimeError, "token limit"):
            read("test", "q", "context", api, think=False)

    def test_only_one_balanced_prefix_can_be_removed(self):
        def parse(text):
            return read("test", "question", "context", lambda *_: dict(
                response=text, done=True, done_reason="stop"))["answer"]
        self.assertEqual(parse("<think>hidden\ntext</think>\nAnswer"), "Answer")
        for invalid in ("<think>a</think>", "<think>unfinished", "ambiguous</think>answer",
                        "<think>a<think>b</think>answer", "text<think>later</think>"):
            with self.assertRaises(RuntimeError):
                parse(invalid)

    def test_reasoning_mode_has_separate_cap(self):
        def api(path, body):
            self.assertIs(body["think"], True)
            self.assertEqual(body["options"]["num_predict"], 2048)
            return dict(response="Answer", done=True, done_reason="stop")
        self.assertEqual(read("test", "q", "context", api, think=True)["answer"], "Answer")
