import json
import unittest
from unittest.mock import Mock
from pathlib import Path
from tempfile import TemporaryDirectory
from evaluation.v2.compact_extraction import CachedModel, ExhaustedExtraction
from evaluation.v2.extraction_checkpoint import cached_extract

def response(reason, text):
    reply = Mock()
    reply.json.return_value = dict(done=True, done_reason=reason, message=dict(content=text))
    return reply

class AuditDataExtractionTest(unittest.TestCase):
    def test_r01_exhausted_retry_behavior(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            llm = Mock(chat_model="local")
            # All attempts fail with length cutoff
            llm.http.post.return_value = response("length", "[")
            model = CachedModel(llm, tmp_path)
            
            with self.assertRaises(ExhaustedExtraction):
                model.complete_json("p", schema={})
            
            self.assertEqual(model.stats["discarded"], 1)
            self.assertEqual(model.stats["cutoffs"], 2) # Both (3, 512) and (1, 1024)
            # Ensure no cache file was written for discarded pass
            self.assertEqual(list(tmp_path.iterdir()), [])

    def test_r01_extraction_checkpoint_discarded_no_save(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            llm = Mock(chat_model="local")
            model = CachedModel(llm, tmp_path)
            model.cache = tmp_path / "cache"
            model.cache.mkdir()
            
            # Simulate a discarded pass in the extraction function
            def mock_extract(turns, m, v1):
                m.stats["discarded"] += 1
                return [(t[0], t[1], t[2], []) for t in turns]
            
            from datetime import datetime
            turns = [(0, datetime.now(), "text", None)]
            
            # First call with discarded=1
            res = cached_extract(turns, model, False, mock_extract)
            
            # Ensure no .extraction.json file was saved in parent of cache
            checkpoints = list(tmp_path.glob("*.extraction.json"))
            self.assertEqual(checkpoints, [])
            self.assertEqual(model.stats["sidecar_hits"], 0)
            
            # Second call - should NOT hit cache because it wasn't saved
            model.stats["discarded"] = 0
            res2 = cached_extract(turns, model, False, mock_extract)
            self.assertEqual(model.stats["sidecar_hits"], 0)

    def test_r01_duplicate_quote_grounding(self):
        from evaluation.v2.compact_extraction import fully_covered
        # If two facts use the same exact quote, but there's only one such sentence in the turn.
        clauses = ["I live in Paris."]
        rows = [
            {"value": "Paris", "source_quote": "I live in Paris."},
            {"value": "France", "source_quote": "I live in Paris."}
        ]
        # fully_covered should return False because rows count (2) != clauses count (1)
        # OR because it requires exactly 1 hit per row.
        self.assertFalse(fully_covered(clauses, rows))

    def test_r01_unsupported_value_rejection(self):
        from backend.app.services.grounding_v2 import valid_value
        # Test values that should be rejected
        self.assertFalse(valid_value("Paris.")) # Ends with period
        self.assertFalse(valid_value("Paris or London")) # Contains 'or'
        self.assertFalse(valid_value("unknown")) # Blacklisted word
        self.assertFalse(valid_value("I'm not sure")) # Contains 'not'
        self.assertTrue(valid_value("Paris")) # Clean value

if __name__ == "__main__":
    unittest.main()


class TestSuccessfulRetryAndReplay(unittest.TestCase):
    """G2: Successful retry and replay with call counter."""
    def test_successful_retry_and_replay_with_call_counter(self):
        from unittest.mock import Mock, patch
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import json
        from evaluation.v2.compact_extraction import CachedModel

        def response(reason, text):
            reply = Mock()
            reply.json.return_value = dict(done=True, done_reason=reason, message=dict(content=text))
            return reply

        llm = Mock(chat_model="local")
        row = dict(memory_type="FACT", subject="user", attribute="city", value="Oslo",
                   content="I live in Oslo.", source_quote="I live in Oslo.", priority="HIGH")
        ok = response("stop", json.dumps([row]))
        # First attempt truncated, second succeeds
        llm.http.post.side_effect = [response("length", "["), ok]
        with TemporaryDirectory() as td:
            tmp = Path(td)
            model = CachedModel(llm, tmp)
            model.begin_turn("I live in Oslo.", lambda _: False)
            result = model.complete_json("retried", schema={})
            self.assertEqual(result, [row])
            self.assertEqual(model.stats["calls"], 2)
            self.assertEqual(model.stats["cutoffs"], 1)
            self.assertEqual(model.stats["recovered"], 1)
            # Replay should hit cache, no additional call
            result2 = model.complete_json("retried", schema={})
            self.assertEqual(result2, [row])
            self.assertEqual(model.stats["reused"], 1)
            self.assertEqual(llm.http.post.call_count, 2)


class TestEqualCountDuplicateEvidence(unittest.TestCase):
    """G2: Equal-count duplicate evidence with passing control."""
    def test_equal_count_duplicate_evidence_passing_control(self):
        from evaluation.v2.compact_extraction import fully_covered
        # Equal counts, distinct quotes, simple clauses -> should be fully covered
        clauses = ["I ran 12 miles.", "I swam 5 laps."]
        rows = [
            dict(value="12", source_quote="I ran 12 miles."),
            dict(value="5", source_quote="I swam 5 laps."),
        ]
        self.assertTrue(fully_covered(clauses, rows))
        # Equal counts but same quote (duplicate) -> not covered
        dup_rows = [
            dict(value="12", source_quote="I ran 12 miles."),
            dict(value="5", source_quote="I ran 12 miles."),
        ]
        self.assertFalse(fully_covered(clauses, dup_rows))
        # Equal counts but compound clause -> not covered
        compound_clauses = ["I ran 12 miles and swam 5 laps."]
        compound_rows = [dict(value="12", source_quote="I ran 12 miles.")]
        self.assertFalse(fully_covered(compound_clauses, compound_rows))


class TestSupportedVsUnsupportedSameQuote(unittest.TestCase):
    """G2: Supported vs unsupported values using the same exact quote."""
    def test_supported_vs_unsupported_same_quote(self):
        from backend.app.services.grounding_v2 import validate
        from backend.app.services.declarations_v2 import Turn
        from datetime import datetime, timezone
        turn = Turn("owner", "1", "user", "I like Paris", datetime(2026, 1, 1, tzinfo=timezone.utc))
        # Supported: value appears in quote, clean value
        supported = dict(field="preference", operation="APPEND", value="Paris", quote="I like Paris")
        self.assertIsNotNone(validate(turn, supported))
        # Unsupported: same quote but value with trailing period
        unsupported_period = dict(field="preference", operation="APPEND", value="Paris.", quote="I like Paris")
        self.assertIsNone(validate(turn, unsupported_period))
        # Unsupported: same quote but value contains conjunction
        unsupported_or = dict(field="preference", operation="APPEND", value="Paris or London", quote="I like Paris")
        self.assertIsNone(validate(turn, unsupported_or))
        # Unsupported: same quote but wrong field/operation
        unsupported_form = dict(field="employer", operation="ADD", value="Paris", quote="I like Paris")
        self.assertIsNone(validate(turn, unsupported_form))
