"""End-to-end chat pipeline test with a stubbed LLM.

Exercises: message storage -> extraction -> temporal versioning -> embedding ->
semantic retrieval -> SSE streaming -> assistant message, all through the real
FastAPI app and PostgreSQL.
"""
from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import provider
from app.vectorstore import NumpyVectorStore


class StubLLM:
    def __init__(self):
        self.calls = 0

    def embed(self, texts):
        out = []
        for t in texts:
            h = hashlib.md5(t.encode()).digest()
            out.append([b / 255.0 for b in h])
        return out

    def complete_json(self, prompt, *, schema=None):
        self.calls += 1
        if self.calls == 1:
            return [
                {"memory_type": "FACT", "category": "general", "subject": "user",
                 "attribute": "name", "value": "Bibek",
                 "content": "The user's name is Bibek.", "priority": "HIGH",
                 "confidence_score": 0.95},
                {"memory_type": "PREFERENCE", "category": "language", "subject": "user",
                 "attribute": "language", "value": "Python",
                 "content": "The user prefers Python.", "priority": "HIGH",
                 "confidence_score": 0.9},
            ]
        return [
            {"memory_type": "PREFERENCE", "category": "language", "subject": "user",
             "attribute": "language", "value": "Go",
             "content": "Actually the user now prefers Go.", "priority": "HIGH",
             "confidence_score": 0.9},
        ]

    def stream_chat(self, *, system, turns, new_user_text):
        def g():
            yield SimpleNamespace(text="Hello ")
            yield SimpleNamespace(text=f"{new_user_text[:5]}!")
        return g()


@pytest.fixture
def stubbed_app(tmp_path):
    stub = StubLLM()

    def fake_get_llm():
        return stub

    def fake_get_vector_store():
        return NumpyVectorStore(str(tmp_path / "vec"), stub)

    provider._llm = None
    provider._vector_store = None
    provider.get_llm = fake_get_llm
    provider.get_vector_store = fake_get_vector_store

    from app.main import app

    yield app, stub

    provider._llm = None
    provider._vector_store = None
    import importlib

    importlib.reload(provider)


@pytest.fixture(autouse=True)
def cleanup_demo_data():
    from app.database import SessionLocal
    from conftest import delete_rows_not_in, snapshot_ids

    before = snapshot_ids(SessionLocal())
    yield
    delete_rows_not_in(before)


def test_chat_streams_and_stores_memory(stubbed_app):
    app, _ = stubbed_app
    client = TestClient(app)

    r = client.post("/api/chat", json={
        "session_id": None,
        "text": "My name is Bibek and I prefer Python.",
        "history": [],
    })
    assert r.status_code == 200
    body = r.text
    assert '"type": "session"' in body
    assert '"type": "delta"' in body
    assert '"type": "done"' in body

    # active atoms were stored (seeded data may also be active; scope to this test's)
    atoms = client.get("/api/memory/atoms?filter=active").json()
    test_atoms = [a for a in atoms if a["attribute"] in {"name", "language"}]
    assert {"name", "language"}.issubset({a["attribute"] for a in test_atoms})


def test_retrieval_returns_stored_atoms(stubbed_app):
    """A question must pull the stored fact into the assistant's context."""
    import json as _json

    app, _ = stubbed_app
    client = TestClient(app)

    client.post("/api/chat", json={
        "session_id": None,
        "text": "My name is Bibek and I prefer Python.",
        "history": [],
    })

    second = client.post("/api/chat", json={
        "session_id": None,
        "text": "What language do I prefer?",
        "history": [],
    })
    done = {}
    for line in second.text.split("\n\n"):
        if '"type": "done"' in line:
            done = _json.loads(line[5:])
    assert done.get("memory_context_count", 0) > 0

    logs = client.get("/api/memory/retrieval-logs").json()
    assert any("language" in l["query_text"] and l["retrieved_memory_ids"]
               for l in logs)


def test_chat_versions_changed_fact(stubbed_app):
    app, _ = stubbed_app
    client = TestClient(app)

    before_versions = client.get("/api/memory/fact-versions").json()
    before_ids = {v["version_id"] for v in before_versions}
    first = client.post("/api/chat", json={
        "session_id": None,
        "text": "My name is Bibek and I prefer Python.",
        "history": [],
    })
    sid = None
    for line in first.text.split("\n\n"):
        if '"type": "session"' in line:
            import json as _json

            sid = _json.loads(line[5:])["session_id"]

    second = client.post("/api/chat", json={
        "session_id": sid,
        "text": "Actually I prefer Go now.",
        "history": [{"role": "user", "content": "My name is Bibek and I prefer Python."}],
    })
    assert '"type": "done"' in second.text

    # temporal versioning: language fact changed to Go, history logged
    # (seed data already has an employer fact-version, so scope to "language")
    versions = client.get("/api/memory/fact-versions").json()
    lang_versions = [v for v in versions if v["attribute"] == "language" and v["version_id"] not in before_ids]
    assert len(lang_versions) == 1
    assert lang_versions[0]["subject"] == "user"
    assert lang_versions[0]["attribute"] == "language"

    lang = [
        a for a in client.get("/api/memory/atoms?filter=active").json()
        if a["attribute"] == "language"
    ]
    assert lang[0]["value"] == "Go"


def test_system_modes_record_only_their_actual_retrieval(stubbed_app):
    app, stub = stubbed_app
    client = TestClient(app)
    sid = client.post("/api/sessions", json={"title": "Mode test"}).json()["session_id"]
    for mode, text in [("none", "My code is Willow."), ("vector", "What code did I give you?")]:
        response = client.post("/api/chat", json={"session_id":sid,"memory_mode":mode,"text":text})
        assert '"type": "done"' in response.text
        trace = client.get(f"/api/sessions/{sid}/memory-view",params={"mode":mode}).json()
        assert trace["query"] == text
        if mode == "none":
            assert trace["stored"] == trace["candidates"] == [] and trace["context"] == ""
        else:
            assert [r["text"] for r in trace["candidates"]] == ["My code is Willow."]
            assert trace["context"] == "My code is Willow."
    assert stub.calls == 0


def test_matched_comparison_replays_without_changing_history(stubbed_app):
    from app.database import SessionLocal
    from app.models import User
    from sqlalchemy import select
    app, _ = stubbed_app
    client = TestClient(app)
    sid = client.post("/api/sessions",json={"title":"Matched replay"}).json()["session_id"]
    client.post("/api/chat",json={"session_id":sid,"memory_mode":"none","text":"My name is Bibek and I prefer Python."})
    history = client.get(f"/api/sessions/{sid}").json()
    response = client.post(f"/api/sessions/{sid}/compare",json={"question":"What is my name?"})
    assert response.status_code == 200
    data = response.json()
    assert data["source_turns"] == 1
    assert data["results"]["none"]["context"] == ""
    for arm in ("raw","atoms","hybrid"):
        assert "Bibek" in data["results"][arm]["context"]
        assert len(data["results"][arm]["context"].encode()) <= 768
    assert client.get(f"/api/sessions/{sid}").json() == history
    with SessionLocal() as db:
        assert db.scalar(select(User).where(User.name=="Temporary replay")) is None


def test_withdrawal_only_closes_previous_personal_fact_in_same_chat(stubbed_app):
    app, _ = stubbed_app
    client = TestClient(app)
    sid = client.post("/api/sessions", json={"title": "Withdrawal"}).json()["session_id"]

    def send(text, session=sid):
        response = client.post("/api/chat", json={"session_id": session, "text": text})
        assert '"type": "done"' in response.text

    def active():
        return {r["value"]: r["memory_id"] for r in
                client.get("/api/memory/atoms?filter=active").json()}

    send("My preferred browser is Quartz 47.")
    send("My supervisor's preferred browser is Birch 12.")
    send("I retract that.")
    send("What browser do I prefer?")
    trace = client.get(f"/api/sessions/{sid}/memory-view", params={"mode": "architecture"}).json()
    assert "Quartz 47" in trace["context"] and "Birch 12" not in trace["context"]
    send("My studio is called Ocean Park.")
    before = active()
    send("That is no longer true.", None)
    assert active()["Ocean Park"] == before["Ocean Park"]
    send("I don't have an answer for that.")
    after = active()
    assert "Ocean Park" not in after
    for value in ("Quartz 47", "Birch 12"):
        assert after[value] == before[value]
    send("What is my studio called?")
    trace = client.get(f"/api/sessions/{sid}/memory-view", params={"mode": "architecture"}).json()
    assert "Ocean Park" not in trace["context"]


def test_vector_cache_reuses_embeddings_and_respects_model_version(stubbed_app):
    app, stub = stubbed_app
    client = TestClient(app)
    seen = []
    embed = stub.embed
    def record(texts):
        seen.extend(texts)
        return embed(texts)
    stub.embed = record
    stub.embedding_cache_key = lambda: "test/version-one"
    sid = client.post("/api/sessions",json={"title":"Embedding cache"}).json()["session_id"]
    def send(q):
        assert '"type": "done"' in client.post("/api/chat",json={"session_id":sid,"memory_mode":"vector","text":q}).text
    send("A saved turn")
    send("First query")
    send("Second query")
    assert seen.count("A saved turn")==1
    stub.embedding_cache_key = lambda: "test/version-two"
    send("Third query")
    assert seen.count("A saved turn")==2


def test_v2_retract_previous_in_same_session(stubbed_app):
    app, _ = stubbed_app
    client = TestClient(app)
    sid = client.post("/api/sessions", json={"title": "V2 withdrawal"}).json()["session_id"]

    def send(text, session=sid):
        response = client.post("/api/chat", json={
            "session_id": session, "text": text, "memory_mode": "architecture_v2",
        })
        assert '"type": "done"' in response.text, response.text

    def values():
        return {row["value"] for row in client.get("/api/memory/atoms?filter=active").json()}

    send("My studio is called Ocean Park.")
    assert "Ocean Park" in values()
    send("I retract that.", None)
    assert "Ocean Park" in values()
    send("I retract that.")
    assert "Ocean Park" not in values()
