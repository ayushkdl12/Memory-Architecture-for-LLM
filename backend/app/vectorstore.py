"""Pluggable vector store.

Default implementation is a simple NumPy cosine-similarity store persisted to
disk (a lean stand-in for FAISS). A ChromaDB backend is provided and is chosen
automatically when `chromadb` is installed and VECTOR_STORE_PROVIDER=chroma.
"""
from __future__ import annotations

import json
import math
import os
import uuid

import numpy as np

from .services.llm import LLMService


class VectorStore:
    """Vector index contract.

    ``upsert`` metadata carries ``user_id`` for every memory atom, and
    ``query`` accepts ``user_id`` so isolation happens BEFORE the top-k cut:
    another user's closer vectors must never displace the caller's eligible
    candidates. ``user_id=None`` is reserved for maintenance/migration code.
    """

    def upsert(self, memory_id: str, content: str, metadata: dict) -> None: ...
    def delete(self, memory_id: str) -> None:
        raise NotImplementedError

    def query(self, embedding: list[float], top_k: int,
              user_id: str | None = None) -> list[dict]:
        raise NotImplementedError


class NumpyVectorStore(VectorStore):
    """In-memory + on-disk cosine-similarity store (small scale: <= 5k atoms)."""

    def __init__(self, directory: str, llm: LLMService):
        self.directory = directory
        self.llm = llm
        os.makedirs(directory, exist_ok=True)
        self._data_path = os.path.join(directory, "records.json")
        self._matrix_path = os.path.join(directory, "matrix.npy")
        self.records: list[dict] = self._load_records()
        self.matrix = self._load_matrix()

    # -- persistence --------------------------------------------------------
    def _load_records(self) -> list[dict]:
        if os.path.exists(self._data_path):
            with open(self._data_path) as f:
                return json.load(f)
        return []

    def _load_matrix(self) -> np.ndarray | None:
        if os.path.exists(self._matrix_path):
            return np.load(self._matrix_path).astype(np.float32)
        return None

    def flush(self):
        with open(self._data_path, "w") as f:
            json.dump(self.records, f)
        if self.matrix is not None and len(self.records):
            np.save(self._matrix_path, self.matrix)
        elif os.path.exists(self._matrix_path):
            os.remove(self._matrix_path)

    # -- ops ------------------------------------------------------------------
    def upsert(self, memory_id: str, content: str, metadata: dict) -> None:
        vec = self.llm.embed([content])[0]
        idx = next(
            (i for i, r in enumerate(self.records) if r["memory_id"] == memory_id),
            None,
        )
        if idx is None:
            self.records.append(
                {
                    "memory_id": memory_id,
                    "content": content,
                    "metadata": metadata,
                    "vector": vec,
                }
            )
        else:
            self.records[idx]["content"] = content
            self.records[idx]["metadata"] = metadata
            self.records[idx]["vector"] = vec
        self._rebuild_matrix()

    def delete(self, memory_id: str) -> None:
        self.records = [r for r in self.records if r["memory_id"] != memory_id]
        self._rebuild_matrix()

    def _rebuild_matrix(self):
        if not self.records:
            self.matrix = None
        else:
            self.matrix = np.array([r["vector"] for r in self.records], dtype=np.float32)
        self.flush()

    def query(self, embedding: list[float], top_k: int,
              user_id: str | None = None) -> list[dict]:
        if not self.records:
            return []
        # Select the eligible rows first, then rank: a global top-k followed by
        # a filter would let another user's closer vectors crowd these out.
        eligible = [i for i, r in enumerate(self.records)
                    if user_id is None
                    or str((r.get("metadata") or {}).get("user_id")) == str(user_id)]
        if not eligible:
            return []
        q = np.array(embedding, dtype=np.float32)
        qn = np.linalg.norm(q)
        if qn == 0:
            return []
        q = q / qn
        matrix = self.matrix[eligible]
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        rows = matrix / norms
        scores = rows @ q
        order = np.argsort(-scores)[: min(top_k, len(eligible))]
        return [
            {
                "memory_id": self.records[eligible[i]]["memory_id"],
                "content": self.records[eligible[i]]["content"],
                "metadata": self.records[eligible[i]]["metadata"],
                "score": float(scores[i]),
            }
            for i in order
        ]


class ChromaVectorStore(VectorStore):
    def __init__(self, directory: str, llm: LLMService):
        import chromadb  # imported lazily so numpy path needs no chromadb

        self.llm = llm
        self.client = chromadb.PersistentClient(path=directory)
        self.collection = self.client.get_or_create_collection(
            name="memory_atoms"
        )

    def upsert(self, memory_id: str, content: str, metadata: dict) -> None:
        e = self.llm.embed([content])[0]
        self.collection.upsert(
            ids=[memory_id],
            embeddings=[e],
            documents=[content],
            metadatas=[metadata],
        )

    def delete(self, memory_id: str) -> None:
        try:
            self.collection.delete(ids=[memory_id])
        except Exception:
            pass

    def query(self, embedding: list[float], top_k: int,
              user_id: str | None = None) -> list[dict]:
        vector = np.asarray(embedding, dtype=np.float32)
        norm = np.linalg.norm(vector)
        count = min(top_k, self.collection.count())
        if not norm or count <= 0:
            return []
        # `where` is applied by Chroma before the n_results cut, so isolation
        # does not depend on post-filtering a global ranking.
        where = {"user_id": str(user_id)} if user_id is not None else None
        res = self.collection.query(
            query_embeddings=[vector.tolist()], n_results=count, where=where,
            include=["documents", "metadatas", "embeddings"],
        )
        if not res["ids"] or not res["ids"][0]:
            return []
        rows = []
        for mid, content, meta, stored in zip(res["ids"][0], res["documents"][0],
                                              res["metadatas"][0], res["embeddings"][0], strict=True):
            denominator = norm * np.linalg.norm(stored)
            score = float(vector @ stored / denominator) if denominator else 0.0
            rows.append(dict(memory_id=mid, content=content, metadata=meta, score=score))
        return sorted(rows, key=lambda row: row["score"], reverse=True)


def build_vector_store(provider: str, directory: str, llm: LLMService) -> VectorStore:
    if provider == "chroma":
        try:
            return ChromaVectorStore(directory, llm)
        except Exception:
            pass  # fall back to numpy
    return NumpyVectorStore(directory, llm)