"""Router-level multi-user isolation using real bearer-token authentication.

Every request's identity comes from the server-side token map, never from the
body or query string. These tests exercise the actual FastAPI routers against
the disposable test database, with two distinct users.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.database import get_db
from app.models import (
    Base,
    ChatSession,
    Document,
    FactVersion,
    MemoryAtom,
    RetrievalLog,
    RetentionLog,
    User,
    UserSettings,
)

USER_A = uuid.UUID("11111111-1111-1111-1111-111111111111")
USER_B = uuid.UUID("22222222-2222-2222-2222-222222222222")
HEAD_A = {"Authorization": "Bearer tok-a"}
HEAD_B = {"Authorization": "Bearer tok-b"}

engine = create_engine(settings.database_url, pool_pre_ping=True)
Base.metadata.create_all(bind=engine, checkfirst=True)
Factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def _atom(user_id, subject, *, expires_at=None):
    return MemoryAtom(
        user_id=user_id, memory_type="FACT", category="general",
        subject=subject, attribute="secret", value=subject,
        content=f"{subject}'s private memory", priority="MEDIUM",
        confidence_score=0.8, is_confirmed=True, is_active=True,
        retention_status="ACTIVE", access_count=0, expires_at=expires_at,
    )


@pytest.fixture
def seeded():
    db = Factory()
    try:
        db.add_all([User(user_id=USER_A, name="A"), User(user_id=USER_B, name="B")])
        db.flush()  # sessions/atoms reference these rows immediately
        sess_a = ChatSession(user_id=USER_A, title="A chat")
        sess_b = ChatSession(user_id=USER_B, title="B chat")
        db.add_all([sess_a, sess_b])
        db.flush()
        past = datetime.now(timezone.utc) - timedelta(days=1)
        atom_a = _atom(USER_A, "alice", expires_at=past)
        atom_b = _atom(USER_B, "bob", expires_at=past)
        atom_a.session_id = sess_a.session_id
        atom_b.session_id = sess_b.session_id
        db.add_all([atom_a, atom_b])
        db.flush()
        doc_a = Document(user_id=USER_A, session_id=sess_a.session_id,
                         filename="a.txt", mime_type="text/plain", char_count=3, preview="aaa")
        doc_b = Document(user_id=USER_B, session_id=sess_b.session_id,
                         filename="b.txt", mime_type="text/plain", char_count=3, preview="bbb")
        db.add_all([doc_a, doc_b])
        db.add_all([
            FactVersion(user_id=USER_A, subject="alice", attribute="secret",
                        new_memory_id=atom_a.memory_id, change_reason="created"),
            FactVersion(user_id=USER_B, subject="bob", attribute="secret",
                        new_memory_id=atom_b.memory_id, change_reason="created"),
            RetrievalLog(session_id=sess_a.session_id, query_text="A query",
                         retrieved_memory_ids=[str(atom_a.memory_id)]),
            RetrievalLog(session_id=sess_b.session_id, query_text="B query",
                         retrieved_memory_ids=[str(atom_b.memory_id)]),
            RetentionLog(memory_id=atom_a.memory_id, action="KEEP", reason="a"),
            RetentionLog(memory_id=atom_b.memory_id, action="KEEP", reason="b"),
        ])
        db.commit()
        yield dict(a_atom=atom_a.memory_id, b_atom=atom_b.memory_id,
                   a_session=sess_a.session_id, b_session=sess_b.session_id,
                   a_doc=doc_a.doc_id, b_doc=doc_b.doc_id)
    finally:
        db.close()
        cleanup = Factory()
        try:
            atom_ids = select(MemoryAtom.memory_id).where(
                MemoryAtom.user_id.in_([USER_A, USER_B]))
            cleanup.execute(delete(RetentionLog).where(RetentionLog.memory_id.in_(atom_ids)))
            cleanup.execute(delete(FactVersion).where(FactVersion.user_id.in_([USER_A, USER_B])))
            session_ids = select(ChatSession.session_id).where(
                ChatSession.user_id.in_([USER_A, USER_B]))
            cleanup.execute(delete(RetrievalLog).where(RetrievalLog.session_id.in_(session_ids)))
            cleanup.execute(delete(MemoryAtom).where(MemoryAtom.user_id.in_([USER_A, USER_B])))
            cleanup.execute(delete(UserSettings).where(UserSettings.user_id.in_([USER_A, USER_B])))
            cleanup.execute(delete(Document).where(Document.user_id.in_([USER_A, USER_B])))
            cleanup.execute(delete(ChatSession).where(ChatSession.user_id.in_([USER_A, USER_B])))
            cleanup.execute(delete(User).where(User.user_id.in_([USER_A, USER_B])))
            cleanup.commit()
        finally:
            cleanup.close()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "token")
    monkeypatch.setattr(settings, "auth_tokens", f"tok-a:{USER_A},tok-b:{USER_B}")

    def override_db():
        db = Factory()
        try:
            yield db
        finally:
            db.close()

    from app.main import app

    app.dependency_overrides[get_db] = override_db
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_token_is_required_and_client_cannot_choose_the_user(client, seeded):
    assert client.get("/api/memory/atoms").status_code == 401
    assert client.get("/api/memory/atoms", headers={"Authorization": "Bearer nope"}).status_code == 401
    # Even a plausible user id in a header changes nothing: the token decides.
    r = client.get("/api/memory/atoms", headers={**HEAD_A, "X-User-Id": str(USER_B)})
    assert r.status_code == 200
    assert [a["subject"] for a in r.json()] == ["alice"]


def test_atoms_and_versions_are_listed_only_for_the_token_user(client, seeded):
    assert [a["subject"] for a in client.get("/api/memory/atoms", headers=HEAD_B).json()] == ["bob"]
    versions = client.get("/api/memory/fact-versions", headers=HEAD_A).json()
    assert len(versions) == 1 and versions[0]["subject"] == "alice"
    versions_b = client.get("/api/memory/fact-versions", headers=HEAD_B).json()
    assert len(versions_b) == 1 and versions_b[0]["subject"] == "bob"


def test_cross_user_atom_update_delete_and_restore_are_rejected(client, seeded):
    bid = seeded["b_atom"]
    for method, path, kwargs in (
        ("PATCH", f"/api/memory/atoms/{bid}", {"json": {"value": "stolen"}}),
        ("DELETE", f"/api/memory/atoms/{bid}", {}),
        ("POST", f"/api/memory/atoms/{bid}/restore", {}),
        ("GET", f"/api/memory/atoms/{bid}/versions", {}),
    ):
        r = client.request(method, path, headers=HEAD_A, **kwargs)
        assert r.status_code == 404, (method, path, r.status_code)
    db = Factory()
    try:
        atom = db.get(MemoryAtom, bid)
        assert atom is not None and atom.value == "bob" and atom.user_id == USER_B
    finally:
        db.close()


def test_logs_are_scoped_through_their_owning_row(client, seeded):
    retrieval = client.get("/api/memory/retrieval-logs", headers=HEAD_A).json()
    assert len(retrieval) == 1 and retrieval[0]["query_text"] == "A query"
    retention = client.get("/api/memory/retention-logs", headers=HEAD_A).json()
    assert len(retention) == 1 and retention[0]["memory_id"] == str(seeded["a_atom"])
    summary = client.get("/api/memory/summary", headers=HEAD_A).json()
    assert summary["active_atoms"] == 1 and summary["retrieval_count"] == 1


def test_sessions_and_documents_are_scoped(client, seeded):
    a = client.get("/api/sessions", headers=HEAD_A).json()
    b = client.get("/api/sessions", headers=HEAD_B).json()
    assert [s["title"] for s in a] == ["A chat"]
    assert [s["title"] for s in b] == ["B chat"]
    assert client.get(f"/api/sessions/{seeded['b_session']}", headers=HEAD_A).status_code == 404
    assert client.patch(f"/api/sessions/{seeded['b_session']}", params={"title": "stolen"},
                        headers=HEAD_A).status_code == 404
    assert client.delete(f"/api/sessions/{seeded['b_session']}", headers=HEAD_A).status_code == 404
    assert [d["filename"] for d in client.get("/api/documents", headers=HEAD_A).json()] == ["a.txt"]
    assert client.delete(f"/api/documents/{seeded['b_doc']}", headers=HEAD_A).status_code == 404
    assert client.post(f"/api/documents/{seeded['b_doc']}/study", headers=HEAD_A,
                       json={"mode": "notes"}).status_code == 404


def test_settings_are_private_to_each_user(client, seeded):
    r = client.put("/api/settings", headers=HEAD_A,
                   json={"custom_instructions": "secret A instruction"})
    assert r.status_code == 200
    assert client.get("/api/settings", headers=HEAD_A).json()["custom_instructions"] == "secret A instruction"
    assert client.get("/api/settings", headers=HEAD_B).json()["custom_instructions"] == ""


def test_retention_sweep_does_not_touch_another_users_memories(client, seeded):
    r = client.post("/api/memory/retention/sweep", headers=HEAD_A, json={"dry_run": False})
    assert r.status_code == 200
    archived_ids = {item["memory_id"] for item in r.json()["archived"]}
    assert str(seeded["a_atom"]) in archived_ids
    assert str(seeded["b_atom"]) not in archived_ids
    db = Factory()
    try:
        b = db.get(MemoryAtom, seeded["b_atom"])
        assert b is not None and b.retention_status == "ACTIVE" and b.is_active
    finally:
        db.close()
