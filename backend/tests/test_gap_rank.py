"""Regression tests for aggregate ranking's exact and morphological signals."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.services.retrieval_v2 import _rank


NOW = datetime(2025, 1, 1, tzinfo=timezone.utc)


def atom(content, *, memory_type="FACT", confirmed=True, priority="MEDIUM", session_id=None):
    return SimpleNamespace(
        content=content,
        memory_type=memory_type,
        is_confirmed=confirmed,
        priority=priority,
        valid_from=NOW,
        session_id=session_id,
    )


def row(content, *, score=0.0, memory_type="FACT", confirmed=True, session_id=None):
    return {
        "atom": atom(content, memory_type=memory_type, confirmed=confirmed, session_id=session_id),
        "score": score,
    }


def test_aggregate_exact_match_outweighs_stem_collision():
    items = [
        row("I like hiking."),
        row("I like hikes."),
    ]
    ranked = _rank(items, "Compare hiking distances", NOW, 2)
    assert ranked[0]["atom"].content == "I like hiking."
    assert ranked[0]["relevance"] > ranked[1]["relevance"]


@pytest.mark.parametrize(
    ("query", "content"),
    [
        ("Compare hiking and running", "I enjoy hikes and runs."),
        ("Compare berries and apples", "I bought berry and apple."),
    ],
)
def test_aggregate_keeps_morphological_recall(query, content):
    items = [row(content)]
    ranked = _rank(items, query, NOW, 1)
    assert ranked[0]["relevance"] > 0
    assert ranked[0]["excerpt"] == content


def test_nonaggregate_keeps_exact_token_matching():
    items = [row("I like hiking."), row("I like hikes.")]
    ranked = _rank(items, "hiking", NOW, 2)
    assert ranked[0]["atom"].content == "I like hiking."
    assert ranked[1]["relevance"] == 0


def test_rule_ordering_is_preserved_for_aggregate_queries():
    items = [
        row("I paid $12 for tickets in March.", memory_type="FACT"),
        row("Always record every purchase.", memory_type="RULE"),
    ]
    ranked = _rank(items, "How much did I spend on tickets?", NOW, 2)
    assert ranked[0]["atom"].memory_type == "RULE"


def test_aggregate_excerpt_and_evidence_order_are_applied():
    items = [row("I paid $12 for tickets in March.", session_id="s1")]
    ranked = _rank(items, "How much did I spend on tickets?", NOW, 1)
    assert ranked[0]["excerpt"] == "I paid $12 for tickets in March."
    assert ranked[0]["relevance"] > 0
