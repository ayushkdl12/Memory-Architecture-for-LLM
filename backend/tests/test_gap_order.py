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
