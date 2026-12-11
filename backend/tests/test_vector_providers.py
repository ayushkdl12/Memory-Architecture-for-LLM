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
