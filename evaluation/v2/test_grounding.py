from dataclasses import replace
import json
import unittest
from unittest.mock import Mock

from backend.app.services.declarations_v2 import SINGLE, extract
from evaluation.v2.evidence import pack_at
from evaluation.v2.local_extractor import local_extractor
from evaluation.v2.test_declarations import turn


class GroundingTest(unittest.TestCase):
    def test_compatible_preferences(self):
        turns = [turn(1, "I like tea."), turn(2, "I also like coffee."),
                 turn(3, "I no longer like tea.")]
        proposals = [dict(field="preference", operation=op, value=v, quote=t.text)
                     for t, op, v in zip(turns, ["APPEND", "APPEND", "WITHDRAW"],
                                         ["tea", "coffee", "tea"])]
        history, pending = extract(turns, "a", propose=Mock(side_effect=proposals))
        self.assertEqual(pending, [])
        now = turns[-1].recorded_at
        text, _ = pack_at(history, "a", SINGLE, as_of=now, known_at=now)
        self.assertIn("coffee", text)
        self.assertNotIn("tea", text)

    def test_reject_incorrect_proposals(self):
        source = turn(1, "I no longer work for Maple 769.")
        good = dict(field="employer", operation="NEGATE", value="Maple 769", quote=source.text)
        for change in [dict(value="Maple"), dict(operation="ADD"), dict(owner="b"),
                       dict(quote="Maple 769"), dict(field="editor")]:
            proposal = Mock(return_value={**good, **change})
            self.assertEqual(extract([source], "a", propose=proposal), ([], ["1"]))

    def test_only_unresolved_authorized_calls(self):
        first = turn(1, "My employer is Oak.")
        new = turn(2, "I now work for Maple 769.")
        answer = dict(field="employer", operation="UPDATE", value="Maple 769", quote=new.text)
        api = Mock(side_effect=[{"version": "1"}, {"models": [{"name": "local", "digest": "d"}]},
                                {"capabilities": ["completion"]},
                                dict(done=True, done_reason="stop", response=json.dumps(answer))])
        propose, _, calls = local_extractor("local", api)
        history, pending = extract([first, replace(new, owner="b"), replace(new, role="assistant"),
                                    new, new], "a", propose=propose)
        self.assertEqual(len(calls), 1)
        self.assertEqual(api.call_args.args[1]["prompt"], new.text)
        self.assertEqual(pending, [])
        self.assertEqual(history[-1].event.source_id, "2")
        self.assertEqual(history[-1].event.value, "Maple 769")

    def test_no_partial_sentence(self):
        self.assertEqual(extract([turn(1, "My employer is Pine. I left.")], "a"), ([], ["1"]))

    def test_incomplete_outputs_do_not_count_as_success(self):
        from evaluation.v2.local_extractor import smoke

        def incomplete(path, body=None):
            return {"version": {"version": "test"},
                    "tags": {"models": [{"name": "local", "digest": "abc"}]},
                    "show": {"capabilities": ["completion"]},
                    "generate": {"done": True, "done_reason": "length"}}[path]

        self.assertEqual(smoke("local", incomplete), dict(passed=0, total=3, model_calls=5))
