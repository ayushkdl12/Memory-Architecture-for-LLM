from dataclasses import replace
from datetime import datetime, timezone
import unittest

from backend.app.services.declarations_v2 import SINGLE, Turn, extract
from evaluation.v2.evidence import pack_at


def turn(i, text):
    return Turn("a", str(i), "user", text, datetime(2026, 1, i, tzinfo=timezone.utc))


class DeclarationTests(unittest.TestCase):
    def test_raw_to_prompt(self):
        old = turn(1, "My preferred editor is Maple 769.")
        new = turn(2, "My primary editor is now Grove 676.")
        events, unresolved = extract([new, old, old], "a")
        self.assertEqual(unresolved, [])
        self.assertEqual(len(events), 2)
        text, omitted = pack_at(events, "a", SINGLE, as_of=new.recorded_at,
                                known_at=new.recorded_at)
        self.assertFalse(omitted)
        self.assertIn("Grove 676", text)
        self.assertNotIn("Maple", text)

    def test_negative_and_relative(self):
        events, _ = extract([turn(1, "My employer is Étoile 7."),
                             turn(2, "My sister’s employer is Étoile 7."),
                             turn(3, "My employer is no longer Étoile 7.")], "a")
        now = events[-1].recorded_at
        text, _ = pack_at(events, "a", SINGLE, as_of=now, known_at=now)
        self.assertIn("sister", text)
        self.assertIn("Étoile 7", text)
        self.assertNotIn("self", text)

    def test_unsupported(self):
        for value in ["maybe Oak", "Elm starting tomorrow", "Oak or Elm", "Oak?",
                      "unknown", "no longer Elm and now Oak"]:
            self.assertEqual(extract([turn(1, "My employer is " + value)], "a"),
                             ([], ["1"]))

    def test_source_boundaries(self):
        source = turn(1, "My employer is Pine.")
        self.assertEqual(extract([replace(source, role="assistant"),
                                  replace(source, owner="b")], "a"), ([], []))
        with self.assertRaises(ValueError):
            extract([source, replace(source, text="My employer is Oak.")], "a")
