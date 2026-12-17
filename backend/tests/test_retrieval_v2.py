"""V2 retrieval tests: ownership-before-top-k, temporal validity, cross-user isolation."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import uuid

from app.models import MemoryAtom, User
from app.services.retrieval_v2 import RetrievalEngineV2


class FakeVS:
    def __init__(self, rows):
        self.rows = rows

    def query(self, embedding, top_k):
        return list(self.rows)


class FakeLLM:
    def embed(self, texts):
        return [[0.1, 0.0, 0.0] for _ in texts]


def _atom(db, user_id, *, mtype="FACT", value="v", attribute="x", subject="user",
          active=True, retention="ACTIVE", valid_from=None, valid_until=None,
          expires_at=None, priority="MEDIUM"):
    now = valid_from or datetime.now(timezone.utc)
    row = MemoryAtom(
        user_id=user_id, session_id=None, source_message_id=None,
        memory_type=mtype, source_quote=None, category="c", subject=subject,
        attribute=attribute, value=value, content=f"content {value}",
        priority=priority, confidence_score=0.5, is_confirmed=True,
        is_active=active, retention_status=retention, access_count=0,
        is_pinned=False, valid_from=now, valid_until=valid_until,
        expires_at=expires_at,
    )
    db.add(row)
    db.flush()
    return row


def test_v2_retrieval_filters_ownership_and_validity(db):
    from app.demo import get_or_create_demo_user
    user = get_or_create_demo_user(db)
    uid = user.user_id
    other = uuid.uuid4()
    db.add(User(user_id=other, name="Other"))
    db.flush()

    a1 = _atom(db, uid, value="alpha", attribute="a")
    stale = _atom(db, uid, value="stale", attribute="stale",
                  valid_until=datetime.now(timezone.utc) - timedelta(days=1))
    expired = _atom(db, uid, value="expired", attribute="expired",
                    expires_at=datetime.now(timezone.utc) - timedelta(hours=1))
    inactive = _atom(db, uid, value="inactive", attribute="inactive", active=False)
    inactive.is_active = False
    theirs = _atom(db, other, value="theirs", attribute="a")
    db.flush()

    vs = FakeVS([
        dict(memory_id=str(a1.memory_id), score=0.9),
        dict(memory_id=str(stale.memory_id), score=0.9),
        dict(memory_id=str(expired.memory_id), score=0.9),
        dict(memory_id=str(inactive.memory_id), score=0.9),
        dict(memory_id=str(theirs.memory_id), score=0.9),
    ])
    engine = RetrievalEngineV2(db, vs, FakeLLM())
    results = engine.retrieve(uid, "query", top_k=8)

    values = {r["atom"].value for r in results}
    assert "alpha" in values
    assert "stale" not in values
    assert "expired" not in values
    assert "inactive" not in values
    assert "theirs" not in values


def test_v2_retrieval_ranking_by_priority(db):
    from app.demo import get_or_create_demo_user
    user = get_or_create_demo_user(db)
    uid = user.user_id

    low = _atom(db, uid, value="low", attribute="low", priority="LOW")
    high = _atom(db, uid, value="high", attribute="high", priority="HIGH")
    crit = _atom(db, uid, value="crit", attribute="crit", priority="CRITICAL")
    db.flush()

    vs = FakeVS([
        dict(memory_id=str(low.memory_id), score=0.99),
        dict(memory_id=str(high.memory_id), score=0.99),
        dict(memory_id=str(crit.memory_id), score=0.99),
    ])
    engine = RetrievalEngineV2(db, vs, FakeLLM())
    results = engine.retrieve(uid, "query", top_k=8)

    order = [r["atom"].value for r in results]
    assert order.index("crit") < order.index("high") < order.index("low")
