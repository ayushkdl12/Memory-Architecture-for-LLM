import json
import unittest
import sys
import tempfile
from unittest.mock import Mock
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timezone

sys.path.insert(0, '.')
sys.path.insert(0, 'backend')

from backend.app.services.grounding_v2 import valid_value, validate
from backend.app.services.declarations_v2 import Turn
from evaluation.v2.compact_extraction import (
    CachedModel, ExhaustedExtraction, schema_for,
)
from evaluation.v2.extraction_checkpoint import cached_extract

def response(reason, text):
    reply = Mock()
    reply.json.return_value = dict(done=True, done_reason=reason, message=dict(content=text))
    return reply

class AuditDataExtractionTest(unittest.TestCase):
    def test_r01_exhausted_retry_behavior(self):
        with TemporaryDirectory() as td:
            tmp = Path(td)
            llm = Mock(chat_model="local")
            llm.http.post.side_effect = [response("length", "["), response("length", "[")]
            model = CachedModel(llm, tmp)
            with self.assertRaises(ExhaustedExtraction):
                model.complete_json("p", schema={})
            self.assertEqual(model.stats["discarded"], 1)

    def test_r01_extraction_checkpoint_discarded_no_save(self):
        with TemporaryDirectory() as td:
            tmp = Path(td)
            cache = tmp / "cache"
            cache.mkdir()
            llm = Mock(chat_model="local")
            model = CachedModel(llm, cache)
            turns = [(0, datetime(2026,1,1,tzinfo=timezone.utc), "text", None)]
            def mock_extract_discard(turns, m, v1):
                m.stats["discarded"] += 1
                raise ExhaustedExtraction("no complete extraction")
            with self.assertRaises(ExhaustedExtraction):
                cached_extract(turns, model, False, mock_extract_discard)
            self.assertEqual(len(list(tmp.glob("*.extraction.json"))), 0)

    def test_r01_duplicate_quote_grounding(self):
        from evaluation.v2.compact_extraction import fully_covered
        clauses = ["I live in Paris."]
        rows = [
            {"value": "Paris", "source_quote": "I live in Paris."},
            {"value": "France", "source_quote": "I live in Paris."}
        ]
        self.assertFalse(fully_covered(clauses, rows))

    def test_r01_unsupported_value_rejection(self):
        self.assertFalse(valid_value("Paris."))
        self.assertFalse(valid_value("Paris or London"))
        self.assertFalse(valid_value("unknown"))
        self.assertTrue(valid_value("Paris"))

class TestSuccessfulRetryAndReplay(unittest.TestCase):
    def test_successful_retry_and_replay_with_call_counter(self):
        llm = Mock(chat_model="local")
        row = dict(memory_type="FACT", subject="user", attribute="city", value="Oslo",
                   content="I live in Oslo.", source_quote="I live in Oslo.", priority="HIGH")
        ok = response("stop", json.dumps([row]))
        llm.http.post.side_effect = [response("length", "["), ok, ok]
        with TemporaryDirectory() as td:
            tmp = Path(td)
            model = CachedModel(llm, tmp)
            model.begin_turn("I live in Oslo.", lambda _: False)
            result = model.complete_json("p", schema={})
            self.assertEqual(result, [row])
            result2 = model.complete_json("p", schema={})
            self.assertEqual(result2, [row])
            self.assertEqual(model.stats["reused"], 1)

class TestEqualCountDuplicateEvidence(unittest.TestCase):
    def test_equal_count_duplicate_evidence_passing_control(self):
        from evaluation.v2.compact_extraction import fully_covered
        clauses = ["I ran 12 miles.", "I swam 5 laps."]
        rows = [
            dict(value="12", source_quote="I ran 12 miles."),
            dict(value="5", source_quote="I swam 5 laps."),
        ]
        self.assertTrue(fully_covered(clauses, rows))

    def test_equal_count_duplicate_quote_rejected(self):
        from evaluation.v2.compact_extraction import fully_covered
        clauses = ["I ran 12 miles.", "I swam 5 laps."]
        dup_rows = [
            dict(value="12", source_quote="I ran 12 miles."),
            dict(value="miles", source_quote="I ran 12 miles."),
        ]
        self.assertFalse(fully_covered(clauses, dup_rows))

class TestSupportedVsUnsupportedSameQuote(unittest.TestCase):
    def test_supported_vs_unsupported_same_quote(self):
        turn = Turn("owner", "1", "user", "I like Paris", datetime(2026, 1, 1, tzinfo=timezone.utc))
        supported = dict(field="preference", operation="APPEND", value="Paris", quote="I like Paris")
        self.assertIsNotNone(validate(turn, supported))
        unsupported_period = dict(field="preference", operation="APPEND", value="Paris.", quote="I like Paris")
        self.assertIsNone(validate(turn, unsupported_period))
        self.assertTrue(valid_value("London"))
        unsupported_london = dict(field="preference", operation="APPEND", value="London", quote="I like Paris")
        self.assertIsNone(validate(turn, unsupported_london))

if __name__ == "__main__":
    unittest.main()
