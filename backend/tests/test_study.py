from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
from app import provider
from app.config import settings
from app.main import app
from app.services.context import assemble_memory_context


def test_document_upload_study_and_delete(monkeypatch):
    client = TestClient(app)
    content = "The sample contains eleven minerals."
    doc = client.post("/api/documents/upload", files={"file": ("lab.txt", content, "text/plain")})
    assert doc.status_code == 200
    url = "/api/documents/" + doc.json()["doc_id"]
    row = dict(question="How many minerals?", answer="Eleven", distractors=["One","Two","Ten"],
               source_id=1)
    monkeypatch.setattr(provider, "get_llm", lambda: SimpleNamespace(complete_json=lambda prompt, **kwargs: {"verdict":"supported"} if "verdict" in kwargs["schema"]["properties"] else {"items":[row]}))
    try:
        for mode in ["ask","notes","quiz"]:
            response = client.post(url+"/study", json={"mode":mode,"question":"Which minerals?","quiz_type":"multiple choice"})
            assert response.status_code == 200
            assert response.json()["items"][0]["quote"] == content
        row["source_id"] = 999
        assert client.post(url+"/study",json={"mode":"quiz"}).status_code == 502
        assert client.post("/api/documents/"+str(uuid4())+"/study", json={"mode":"notes"}).status_code == 404
    finally:
        assert client.delete(url).status_code == 204


def test_prompt_budget_and_visibility(monkeypatch):
    monkeypatch.setattr(settings, "context_char_budget", 120)
    atom = SimpleNamespace(memory_type="FACT", priority="HIGH", is_confirmed=False,
                           valid_from=None, content="x"*500)
    items = [{"atom":atom},{"atom":atom}]
    context, included = assemble_memory_context(items)
    assert len(context) <= 120
    assert included == items[:1]
    assert "unconfirmed" in context


def test_true_false_key_comes_from_source_numbers():
    client = TestClient(app)
    response = client.post("/api/documents/upload", files={"file": ("article.txt",
        "There are 17 folders. Each folder is blue.", "text/plain")})
    url = "/api/documents/" + response.json()["doc_id"]
    try:
        items = client.post(url+"/study", json={"mode":"quiz","quiz_type":"true or false"}).json()["items"]
        assert [row["answer"] for row in items] == ["False","True"]
        assert "18" in items[0]["question"] and "17" in items[0]["quote"]
    finally:
        client.delete(url).raise_for_status()
