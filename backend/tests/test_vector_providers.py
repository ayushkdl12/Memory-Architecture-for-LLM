import pytest

from app.vectorstore import ChromaVectorStore, NumpyVectorStore, build_vector_store


@pytest.mark.parametrize("provider,expected", [("numpy", NumpyVectorStore), ("chroma", ChromaVectorStore)])
def test_provider_returns_retrieval_contract(tmp_path, provider, expected):
    if provider == "chroma":
        pytest.importorskip("chromadb")

    class Encoder:
        def embed(self, texts):
            return [[1., 0.] if t == "running" else [0., 1.] for t in texts]

    store = build_vector_store(provider, str(tmp_path), Encoder())
    assert isinstance(store, expected)
    for mid, text in [("a", "running"), ("b", "reading")]:
        store.upsert(mid, text, {"kind": "GOAL"})
    match, = store.query([1., 0.], 1)
    assert match["memory_id"] == "a"
    assert match["score"] == pytest.approx(1)
    store.delete("a")
    assert store.query([1., 0.], 1)[0]["memory_id"] == "b"


@pytest.mark.parametrize("provider", ["numpy", "chroma"])
def test_query_is_user_scoped_before_top_k(tmp_path, provider):
    """Another user's closer vectors must not crowd out the caller's rows."""
    if provider == "chroma":
        pytest.importorskip("chromadb")

    class Encoder:
        vectors = {"b1": [1., 0.], "b2": [1., 0.], "a1": [0.6, 0.8]}

        def embed(self, texts):
            return [self.vectors[t] for t in texts]

    store = build_vector_store(provider, str(tmp_path), Encoder())
    store.upsert("b1", "b1", {"user_id": "B"})
    store.upsert("b2", "b2", {"user_id": "B"})
    store.upsert("a1", "a1", {"user_id": "A"})

    # B's rows score 1.0, A's only 0.6: a global top-1 would return B.
    top_for_a = store.query([1., 0.], 1, user_id="A")
    assert [r["memory_id"] for r in top_for_a] == ["a1"]

    assert {r["memory_id"] for r in store.query([1., 0.], 3)} == {"a1", "b1", "b2"}
    assert store.query([1., 0.], 3, user_id="C") == []
