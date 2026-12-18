"""V2 temporal conflict resolution tests (Section 5-B / Section 6).

Uses isolated disposable databases. Verified identity before running.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.demo import get_or_create_demo_user
from app.models import ChatSession, FactVersion, MemoryAtom, Message
from app.services.temporal_v2 import TemporalManagerV2

FAST = {
    "memory_type": "FACT",
    "category": "project",
    "subject": "user",
    "attribute": "language",
    "value": "Python",
    "content": "The user prefers Python.",
    "priority": "HIGH",
    "confidence_score": 0.9,
    "polarity": "positive",
    "status": "explicit",
}


def _run(db, atoms, now=None):
    user = get_or_create_demo_user(db)
    sess = ChatSession(user_id=user.user_id, title="test")
    db.add(sess)
    db.flush()
    msg = Message(session_id=sess.session_id, role="user", content="hi")
    db.add(msg)
    db.flush()
    mgr = TemporalManagerV2(db, now=now)
    created = mgr.process_atoms(user.user_id, sess.session_id, msg.message_id, atoms)
    db.flush()
    return created


def test_v2_new_fact_inserted_as_active(db):
    created = _run(db, [FAST])
    assert created[0].action == "ADD"
    row = db.get(MemoryAtom, created[0].memory_id)
    assert row.is_active is True
    assert row.valid_until is None


def test_v2_value_change_versions_fact(db):
    first = _run(db, [FAST])[0]
    changed = dict(FAST, value="Go", content="Actually prefers Go now.")
    second = _run(db, [changed])[0]

    assert second.action == "UPDATE_NEW"
    assert second.closed_memory_id == first.memory_id
    old = db.get(MemoryAtom, first.memory_id)
    new = db.get(MemoryAtom, second.memory_id)
    assert old.is_active is False
    assert old.valid_until is not None
    assert new.is_active is True
    assert new.valid_until is None
    version = db.scalars(select(FactVersion).where(FactVersion.attribute == "language")).all()
    assert any(v.old_memory_id == first.memory_id and v.new_memory_id == second.memory_id for v in version)


def test_v2_same_value_reinforces_without_duplicate(db):
    first = _run(db, [FAST])[0]
    second = _run(db, [{**FAST, "content": "Python is the preferred language."}])[0]
    assert second.action == "REINFORCE"
    assert second.memory_id == first.memory_id
    active = db.scalars(
        select(MemoryAtom).where(
            MemoryAtom.is_active.is_(True),
            MemoryAtom.attribute == "language"
        )
    ).all()
    assert len(active) == 1


def test_v2_selective_withdrawal_closes_only_named_slot(db):
    first, second = _run(db, [FAST, dict(FAST, attribute="instrument", value="Piano")])
    mgr = TemporalManagerV2(db)
    lang = db.get(MemoryAtom, first.memory_id)
    result = mgr.process_atoms(
        lang.user_id, lang.session_id, None,
        [{"memory_type": "FACT", "category": "general", "subject": "user",
          "attribute": "language", "value": "", "content": "",
          "polarity": "negative", "status": "explicit", "operation": "WITHDRAW"}],
    )
    assert result[0].action == "WITHDRAW"
    assert lang.is_active is False
    assert db.get(MemoryAtom, second.memory_id).is_active is True


def test_v2_negation_does_not_become_positive_fact(db):
    first = _run(db, [FAST])[0]
    mgr = TemporalManagerV2(db)
    result = mgr.process_atoms(
        db.get(MemoryAtom, first.memory_id).user_id,
        db.get(MemoryAtom, first.memory_id).session_id,
        None,
        [{"memory_type": "FACT", "category": "general", "subject": "user",
          "attribute": "language", "value": "", "content": "",
          "polarity": "negative", "status": "explicit", "operation": "NEGATE"}],
    )
    assert result[0].action == "NEGATE"
    assert db.get(MemoryAtom, first.memory_id).is_active is False


def test_v2_future_statement_does_not_activate_early(db):
    future = datetime.now(timezone.utc) + timedelta(days=30)
    atom = dict(FAST, effective_at=future)
    created = _run(db, [atom], now=datetime.now(timezone.utc))[0]
    row = db.get(MemoryAtom, created.memory_id)
    assert row.valid_from == future
    # Not yet current under the clock
    mgr = TemporalManagerV2(db, now=datetime.now(timezone.utc))
    assert mgr._find_active(row.user_id, row.subject, row.attribute, row.memory_type) is None


def test_v2_third_party_subject_never_touches_user_slot(db):
    third = dict(FAST, subject="colleague", attribute="language", value="Java",
                 content="Colleague prefers Java.")
    created = _run(db, [third])
    assert created[0].action == "NOOP"
    assert db.scalars(select(MemoryAtom).where(MemoryAtom.subject == "colleague")).first() is None


def test_v2_compatible_goals_preserved_separately(db):
    g1 = dict(FAST, memory_type="GOAL", attribute="running distance", value="5 km")
    g2 = dict(FAST, memory_type="GOAL", attribute="reading target", value="12 books")
    c1, c2 = _run(db, [g1, g2])
    assert c1.action == "ADD" and c2.action == "ADD"
    assert db.get(MemoryAtom, c1.memory_id).is_active is True
    assert db.get(MemoryAtom, c2.memory_id).is_active is True


def test_v2_cross_user_isolation(db):
    import uuid
    from app.models import User
    user = get_or_create_demo_user(db)
    other = User(user_id=uuid.uuid4(), name="Other")
    db.add(other)
    db.flush()
    mgr = TemporalManagerV2(db)
    r1 = mgr.process_atoms(user.user_id, None, None, [FAST])[0]
    r2 = mgr.process_atoms(other.user_id, None, None, [dict(FAST, value="Ruby")])[0]
    assert r1.action == "ADD" and r2.action == "ADD"
    own = db.scalars(select(MemoryAtom).where(
        MemoryAtom.subject == "user", MemoryAtom.attribute == "language",
        MemoryAtom.user_id == user.user_id, MemoryAtom.is_active.is_(True))).all()
    assert len(own) == 1


def test_v2_past_valid_until_excluded(db):
    past = datetime.now(timezone.utc) - timedelta(days=5)
    atom = dict(FAST, valid_until=past)
    # set valid_until via direct construct then check retrieval filter
    created = _run(db, [atom])[0]
    row = db.get(MemoryAtom, created.memory_id)
    assert row.valid_until == past
    mgr = TemporalManagerV2(db)
    assert mgr._find_active(row.user_id, "user", "language", "FACT") is None


@pytest.mark.parametrize("op", ["WITHDRAW", "NEGATE", "EXPIRE", "ADD"])
def test_selective_same_attribute(db, op):
    tea = dict(FAST, memory_type="PREFERENCE", attribute="drink", value="tea", operation="APPEND")
    first, second = _run(db, [tea, dict(tea, value="coffee")])
    assert _run(db, [dict(tea, operation=op, value="", polarity="negative")])[0].action == "NOOP"
    _run(db, [dict(tea, operation=op, polarity="negative")])
    assert not db.get(MemoryAtom, first.memory_id).is_active
    assert db.get(MemoryAtom, second.memory_id).is_active


def test_explicit_target_scoped_to_slot(db):
    first = _run(db, [FAST])[0]
    change = dict(FAST, operation="UPDATE", value="Rust", supersedes=str(first.memory_id))
    assert _run(db, [dict(change, attribute="editor")])[0].action == "NOOP"
    assert db.get(MemoryAtom, first.memory_id).is_active
    assert _run(db, [change])[0].closed_memory_id == first.memory_id
    assert _run(db, [change])[0].action == "NOOP"


@pytest.mark.parametrize("op", ["NOOP", "bad-operation", "REINFORCE"])
def test_no_unintended_insert(db, op):
    assert _run(db, [dict(FAST, operation=op)])[0].action == "NOOP"
    assert db.scalar(select(MemoryAtom)) is None
