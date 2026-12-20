import pytest
from datetime import datetime, timezone
from backend.app.services.context_v2 import assemble_v2_context
from backend.app.models import MemoryAtom

def test_aggregate_context_chronological_order_with_dates():
    # Setup atoms from different sessions and dates
    atom1 = MemoryAtom(
        content="I spent $10 on coffee",
        memory_type="EVENT",
        valid_from=datetime(2023, 11, 1, tzinfo=timezone.utc),
        session_id="s1",
        is_confirmed=True
    )
    atom2 = MemoryAtom(
        content="I spent $20 on lunch",
        memory_type="EVENT",
        valid_from=datetime(2023, 10, 1, tzinfo=timezone.utc),
        session_id="s2",
        is_confirmed=True
    )

    items = [
        {"atom": atom1, "score": 0.9},
        {"atom": atom2, "score": 0.8}
    ]

    # Query that triggers aggregate context
    question = "How much did I spend in total?"

    block, kept = assemble_v2_context(items, question)

    # Check that it's in chronological order (atom2 then atom1)
    # And includes dates.
    assert "Session 1 (Oct 2023): I spent $20 on lunch" in block
    assert "Session 2 (Nov 2023): I spent $10 on coffee" in block
    assert block.find("Session 1") < block.find("Session 2")

def test_aggregate_context_deduplication():
    atom1 = MemoryAtom(
        content="Same content",
        memory_type="EVENT",
        valid_from=datetime(2023, 11, 1, tzinfo=timezone.utc),
        session_id="s1",
        is_confirmed=True
    )
    # Duplicate atom in same session
    item1 = {"atom": atom1, "score": 0.9}
    item2 = {"atom": atom1, "score": 0.8}

    items = [item1, item2]
    question = "What is the total?"

    block, kept = assemble_v2_context(items, question)

    # Should only appear once if content AND timestamp are same
    assert block.count("Same content") == 1

def test_aggregate_context_no_deduplication_different_dates():
    # Same content, different dates should NOT be deduped for aggregate
    atom1 = MemoryAtom(
        content="I bought a coffee",
        memory_type="EVENT",
        valid_from=datetime(2023, 11, 1, tzinfo=timezone.utc),
        session_id="s1",
        is_confirmed=True
    )
    atom2 = MemoryAtom(
        content="I bought a coffee",
        memory_type="EVENT",
        valid_from=datetime(2023, 11, 2, tzinfo=timezone.utc),
        session_id="s1",
        is_confirmed=True
    )
    items = [{"atom": atom1, "score": 0.9}, {"atom": atom2, "score": 0.8}]
    question = "How many coffees?"

    block, kept = assemble_v2_context(items, question)
    assert block.count("I bought a coffee") == 2

def test_aggregate_context_consistency_single_item():
    atom1 = MemoryAtom(
        content="Single item",
        memory_type="EVENT",
        valid_from=datetime(2023, 11, 1, tzinfo=timezone.utc),
        session_id="s1",
        is_confirmed=True
    )
    items = [{"atom": atom1, "score": 0.9}]
    # Even with one item, aggregate query should use report format now
    question = "What is the total?"

    block, kept = assemble_v2_context(items, question)
    assert "User history" in block
    assert "Session 1 (Nov 2023): Single item" in block
    assert "Reply with just the result and unit" in block
