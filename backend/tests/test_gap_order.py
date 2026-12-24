from datetime import datetime, timezone
from types import SimpleNamespace

from app.services.multi_session import evidence_order

WEIGHTS = {"hiking": 1.0, "swimming": 1.0}
TERMS = set(WEIGHTS)


def row(session, content, relevance, *, mtype="EVENT", confirmed=True):
    return {
        "atom": SimpleNamespace(
            session_id=session, memory_type=mtype, is_confirmed=confirmed,
        ),
        "excerpt": content,
        "relevance": relevance,
    }


def tokens(text):
    return set(text.casefold().split())


def order(rows, top_k):
    return evidence_order(rows, TERMS, WEIGHTS, tokens, top_k)


def test_cross_session_complement_is_selected_over_same_session_topic():
    rows = [
        row("s1", "hiking trip", 0.80),
        row("s1", "hiking trail", 0.74),
        row("s2", "swimming lesson", 0.62),
    ]
    selected = order(rows, 2)
    assert [r["excerpt"] for r in selected[:2]] == ["hiking trip", "swimming lesson"]


def test_strong_matching_evidence_beats_weak_novel_session():
    rows = [
        row("s1", "hiking guide", 0.90),
        row("s1", "hiking notes", 0.60),
        row("s2", "swimming notes", 0.40),
    ]
    selected = order(rows, 2)
    assert [r["excerpt"] for r in selected[:2]] == ["hiking guide", "hiking notes"]


def test_duplicate_quote_does_not_displace_complementary_session():
    rows = [
        row("s1", "hiking trip", 0.90),
        row("s1", "hiking trip", 0.85),
        row("s2", "swimming lesson", 0.50),
    ]
    selected = order(rows, 2)
    assert [r["excerpt"] for r in selected[:2]] == ["hiking trip", "swimming lesson"]


def test_rules_keep_precedence_over_novel_evidence():
    rows = [
        row("s1", "hiking trip", 0.95),
        row("s2", "swimming lesson", 0.90),
        row("s1", "always log hiking", 0.10, mtype="RULE"),
    ]
    assert order(rows, 1)[0]["excerpt"] == "always log hiking"


def test_same_day_echo_yields_to_uncovered_topic_but_is_not_dropped():
    rows = [
        row("s1", "hiking trip", 0.90),
        row("s2", "Hiking trip", 0.85),
        row("s3", "swimming lesson", 0.50),
    ]
    for item in rows:
        item["atom"].valid_from = datetime(2025, 1, 1, tzinfo=timezone.utc)
    assert order(rows, 2) == [rows[0], rows[2], rows[1]]
    # A separate day provides independent evidence.
    rows[1]["atom"].valid_from = rows[1]["atom"].valid_from.replace(day=2)
    assert order(rows, 2)[:2] == rows[:2]


def test_unrelated_row_does_not_displace_echo_when_topic_is_missing():
    rows = [row("s1", "hiking trip", 0.9), row("s2", "hiking trip", 0.8),
            row("s3", "gardening", 0.1)]
    for item in rows:
        item["atom"].valid_from = datetime(2025, 1, 1, tzinfo=timezone.utc)
    assert order(rows, 2)[:2] == rows[:2]
