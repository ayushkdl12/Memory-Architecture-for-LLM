from dataclasses import replace
import unittest
from evaluation.v2.evidence import Event, pack


class ReplayTest(unittest.TestCase):
    old = Event("alice", "self", "work", "editor", "Maple 769", "s1", "ADD")

    def test_replace(self):
        new = replace(self.old, operation="UPDATE", value="Grove 676", source_id="s2")
        text, omitted = pack([self.old, new, replace(new, owner="bob", value="secret")],
                             "alice", {"editor"})
        self.assertIn("Grove 676", text)
        self.assertNotIn("Maple", text)
        self.assertNotIn("secret", text)
        self.assertFalse(omitted)

    def test_preferences(self):
        a = replace(self.old, field="drink", value="tea")
        b = replace(a, value="coffee", source_id="s2")
        text, _ = pack([a, b, replace(a, operation="WITHDRAW")], "alice", {"editor"})
        self.assertIn("coffee", text)
        self.assertNotIn("tea", text)

    def test_no_partial_unicode(self):
        event = replace(self.old, value="東京" * 200)
        self.assertEqual(pack([event], "alice", {"editor"}), ("", ["s1"]))

    def test_ambiguous_add(self):
        with self.assertRaises(ValueError):
            pack([self.old, replace(self.old, value="other")], "alice", {"editor"})
