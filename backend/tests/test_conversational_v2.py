from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

from app.demo import get_or_create_demo_user
from app.models import ChatSession, Message
from app.services.context_v2 import assemble_v2_context
from app.services.extractor_v2 import MemoryExtractorV2
from app.services.retrieval_v2 import RetrievalEngineV2
from app.services.temporal_v2 import TemporalManagerV2


def test_mixed_turn_keeps_only_personal_statement():
    model = Mock()
    source = "We spent €24.50 on a ceramic bowl at the fair."
    atoms = MemoryExtractorV2(model).extract(f"Thanks! {source} What did I buy?", "")
    assert len(atoms) == 1
    assert atoms[0]["value"] == atoms[0]["source_quote"] == source
    assert atoms[0]["memory_type"] == "EVENT"
    model.complete_json.assert_not_called()


@pytest.mark.parametrize("text", [
    "Could I have spent 42 dollars at the store?",
    "I might have spent 42 dollars at the store.",
    "I never spent 42 dollars at the store.",
    "If I bought 42 postcards, I could sell them.",
])
def test_no_episodic_assertion_from_uncertainty(text):
    llm = Mock()
    llm.complete_json.return_value = []
    assert MemoryExtractorV2(llm).extract(text, "") == []


def test_cross_session_retrieval_and_withdrawal(db):
    user = get_or_create_demo_user(db)
    now = datetime.now(timezone.utc)
    sentences = [
        "I paid $17 for a climbing lesson in April.",
        "I paid $23 for a climbing lesson in May.",
        "I bought a new pair of headphones last weekend.",
    ]
    llm = Mock()
    llm.embed.return_value = [[1.0]]
    index = Mock()
    index.query.return_value = []
    for i, text in enumerate(sentences):
        session = ChatSession(user_id=user.user_id, title="test")
        db.add(session)
        db.flush()
        msg = Message(session_id=session.session_id, role="user", content=text)
        db.add(msg)
        db.flush()
        atoms = MemoryExtractorV2(llm).extract(text, "")
        TemporalManagerV2(db, now=now-timedelta(days=3-i)).process_atoms(
            user.user_id, session.session_id, msg.message_id, atoms
        )
    engine = RetrievalEngineV2(db, index, llm, now=now)
    query = "How much did I pay for climbing lessons in total?"
    hits = engine.retrieve(user.user_id, query, top_k=2)
    index.query.assert_called_once()
    block, kept = assemble_v2_context(hits, query, byte_budget=768)
    assert [item["atom"].content for item in kept] == sentences[:2]
    assert block.index("$17") < block.index("$23") and "headphones" not in block
    assert "Session 2" in block and "Combine distinct" in block
    assert assemble_v2_context(hits, query, byte_budget=20) == ("", [])
    first = kept[0]["atom"]
    assert TemporalManagerV2(db).withdraw_previous(
        user.user_id, "I retract my last answer.", first.source_message_id
    ) == first.memory_id
    hits = engine.retrieve(user.user_id, query)
    assert first not in [r["atom"] for r in hits]


def test_temporal_opening_and_object_move_are_events():
    reader = MemoryExtractorV2(None, max_passes=0)
    for text in ("When I visited Quito I bought a book called Indigo Glass.",
                 "I moved the outdoor cushions to the garage yesterday."):
        atom, = reader.extract(text, "")
        assert atom["memory_type"] == "EVENT" and atom["source_quote"] == text
    assert not reader.extract("When I visited Quito, what did I buy?", "")
    assert reader.extract("I moved to Oslo.", "")[0]["attribute"] == "location"


def test_average_retrieves_complementary_session_before_duplicate():
    from types import SimpleNamespace
    from app.services.retrieval_v2 import _rank

    now = datetime.now(timezone.utc)
    items = [
        dict(score=score, atom=SimpleNamespace(
            content=text, session_id=sid, valid_from=now, is_confirmed=True,
            memory_type="EVENT", priority="MEDIUM", subject="user"
        ))
        for score, sid, text in [
            (0.93, 1, "The climbing lesson fee was $20."),
            (0.90, 1, "I paid the climbing lesson fee yesterday."),
            (0.85, 2, "The climbing lesson fee was $30."),
        ]
    ]
    query = "What was my average climbing lesson fee?"
    selected = _rank(items, query, now, 2)[:2]
    assert [item["atom"].session_id for item in selected] == [1, 2]
    block, _ = assemble_v2_context(selected, query, byte_budget=768)
    assert "Combine distinct" in block and "$30" in block


def test_short_completed_action_survives_without_model_support():
    text = "I finished the mural."
    atoms = MemoryExtractorV2(None, max_passes=0).extract(text, "")
    assert [a["source_quote"] for a in atoms] == [text]
    for text in ("I might finish the mural.", "I was thinking about it.",
                 "I wanted to paint.", "I finished it."):
        assert MemoryExtractorV2(None, max_passes=0).extract(text, "") == []


def test_aggregate_promotes_reports_and_keeps_corrections():
    from types import SimpleNamespace
    from app.services.retrieval_v2 import _rank

    now = datetime.now(timezone.utc)
    query = "How much did I spend on pottery in total?"
    def report(content, sid, score):
        return dict(score=score, atom=SimpleNamespace(
            content=content, session_id=sid, valid_from=now + timedelta(seconds=sid),
            is_confirmed=True, memory_type="EVENT", priority="MEDIUM", subject="user",
            category="personal_report"
        ))

    rows = [
        report("How much did I spend on pottery?", 4, .9),
        report("I spent $24 on pottery. Where is the museum?", 1, .77),
        report("I spent $24 on pottery.", 1, .78),
        report("I spent $15 on pottery.", 2, .75),
        report("I spent $9 on pottery. Actually it was $8.", 3, .72),
    ]
    hits = _rank(rows, query, now, 5)
    assert hits[0]["atom"].session_id in (1, 2)
    block, kept = assemble_v2_context(hits, query, byte_budget=768)
    assert block.count("$24") == 1 and "$15" in block and "museum" not in block
    assert "Actually it was $8." in block and len(kept) == 4
    assert "Add matching amounts" in block


@pytest.mark.parametrize(("query", "cue"), [
    ("What percentage of my income went to rent?", "Divide the part"),
    ("How many miles are left?", "Subtract"),
    ("Was my first score higher than my second?", "Compare"),
    ("What was my average pace?", "Divide the sum"),
])
def test_aggregate_operation(query, cue):
    from app.services.aggregation import AGGREGATE_QUERY, instruction
    assert AGGREGATE_QUERY.search(query) and cue in instruction(query)


def test_aggregate_retrieves_distinct_activities_before_repeats():
    from types import SimpleNamespace
    from app.services.retrieval_v2 import _rank
    now = datetime.now(timezone.utc)
    rows = [dict(score=score, atom=SimpleNamespace(
        content=text, session_id=sid, valid_from=now, is_confirmed=True,
        memory_type="EVENT", priority="MEDIUM", subject="user"
    )) for score, sid, text in [
        (.99, 1, "I spent a total of $80 on paint."),
        (.98, 1, "I spent a total of $80 on paint."),
        (.98, 3, "I spent a total of $20 last month."),
        (.34, 2, "I paid $25 for brushes."),
    ]]
    hits = _rank(rows, "How much did I spend in total on paint and brushes last month?", now, 2)
    assert {r["atom"].session_id for r in hits[:2]} == {1, 2}


def test_expense_arithmetic_is_bounded_and_grounded():
    from types import SimpleNamespace
    from app.services.multi_session import expense_check

    def payment(text):
        return dict(atom=SimpleNamespace(
            content=text, source_quote=text, memory_type="EVENT", is_confirmed=True,
            session_id=text, valid_from=datetime.now(timezone.utc), subject="user"
        ))

    first = payment("I paid €12.25 for a pottery class in May.")
    second = payment("I spent €10.50 on a pottery class in June.")
    question = "How much did I spend on a pottery class in total?"
    rows = [first, second]
    block, _ = assemble_v2_context(rows, question, byte_budget=768)
    assert "12.25 + 10.50 = €22.75" in block
    small, kept = assemble_v2_context(rows, question, byte_budget=len(block.encode())-1)
    assert len(kept) == 2 and "€22.75" not in small
    assert not expense_check(question, [first, first])
    assert not expense_check(question, [first, payment("I paid $10 for a pottery class in June.")])
    assert not expense_check(question, [first, payment("I paid €10 for a music class in June.")])
    assert not expense_check(question + " Last month?", rows)
    assert not expense_check("How much did I spend on a pottery class in total in July?", rows)
    second["atom"].is_confirmed = False
    assert not expense_check(question, rows)
