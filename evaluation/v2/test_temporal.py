from dataclasses import replace
from datetime import datetime, timezone
import unittest

from backend.app.services.temporal_v2 import Event, TimedEvent
from evaluation.v2.evidence import pack_at


def day(n):
    return datetime(2026, 1, n, tzinfo=timezone.utc)


def change(n, value, op="UPDATE", recorded=None, **attrs):
    event = Event("a", "self", "work", "employer", value, f"s{n}", op)
    return TimedEvent(replace(event, **attrs), day(n), day(recorded or n))


def context(history, effective=10, recorded=10):
    return pack_at(history, "a", {"employer"}, as_of=day(effective), known_at=day(recorded))[0]


class TemporalTests(unittest.TestCase):
    def test_future_boundary(self):
        history = [change(1, "Oak", "ADD"), change(5, "Pine", recorded=2)]
        self.assertIn("Oak", context(history, 4))
        self.assertNotIn("Pine", context(history, 4))
        self.assertIn("Pine", context(history, 5))
        self.assertNotIn("Oak", context(history, 5))

    def test_late_correction(self):
        history = [change(1, "Oak"), change(5, "Pine"), change(3, "Elm", recorded=7)]
        self.assertIn("Oak", context(history, 4, 6))
        self.assertIn("Elm", context(history, 4, 7))
        self.assertIn("Pine", context(history))

    def test_expiry_cannot_close_replacement(self):
        history = [change(1, "Oak"), change(2, "Pine"), change(3, "Oak"),
                   change(4, "Oak", "EXPIRE", target_id="s1")]
        self.assertIn("Oak", context(history))
        self.assertFalse(context(history + [change(5, "Oak", "EXPIRE", target_id="s3")]))

    def test_scoped_withdrawal(self):
        history = [change(1, "Oak"), change(2, "Oak", entity="sister"),
                   change(3, "Oak", "NEGATE"), change(4, "secret", owner="b")]
        self.assertNotIn("self", context(history))
        self.assertNotIn("secret", context(history))
        self.assertIn("sister", context(history))

    def test_collection(self):
        history = [change(1, "tea", "ADD", field="drink"),
                   change(2, "coffee", "APPEND", field="drink"),
                   change(3, "tea", "WITHDRAW", field="drink")]
        self.assertIn("coffee", context(history))
        self.assertNotIn("tea", context(history))

    def test_reinforcement_and_noop(self):
        first = change(1, "Oak")
        self.assertEqual(context([first]), context([first, change(2, "Oak", "REINFORCE"),
                                                    change(3, "Pine", "NOOP")]))
        with self.assertRaises(ValueError):
            context([change(2, "Oak", "REINFORCE")])

    def test_retry_and_timezone(self):
        first = change(1, "Oak")
        second = change(1, "Pine", recorded=2)
        retry = replace(first, recorded_at=day(3))
        self.assertIn("Pine", context([retry, second, first]))
        with self.assertRaises(ValueError):
            context([replace(first, effective_at=day(1).replace(tzinfo=None))])
