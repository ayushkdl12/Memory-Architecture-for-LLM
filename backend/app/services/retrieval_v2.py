"""Retrieval engine for Memory Architecture V2 (Section 5-B).

Filters ownership, temporal validity, withdrawal, expiration and deletion
*before* ranking. Priority must never resurrect an obsolete value.
"""
from __future__ import annotations

import math
import re
import uuid
from collections import Counter
from datetime import datetime, timezone

from sqlalchemy import select

from ..models import MemoryAtom
from ..vectorstore import VectorStore
from .aggregation import AGGREGATE_QUERY, evidence
from .llm import LLMService
from .multi_session import evidence_order, stems, topics

PRIORITY_RANK = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
TASK_KEYWORDS = ("task", "goal", "objective", "todo", "plan", "finish", "complete",
                 "deadline", "progress", "next")
RECENCY_HALF_LIFE_DAYS = 30.0


def _recency(atom: MemoryAtom, now: datetime) -> float:
    age = max(0.0, (now - atom.valid_from).total_seconds() / 86400.0)
    return math.exp(-age / RECENCY_HALF_LIFE_DAYS)


_STOP = set("""
a an the in on for of and or to at by from with about as it that this those these
do did does can could would is was were are have has had i me my we our you your
what which who where when how many much why most currently now recently
""".split())


def _terms(text):
    words = re.findall(r"\w+", text.casefold())
    return {w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w
            for w in words if len(w) > 1 and w not in _STOP}


def _rank(items, query, now, top_k):
    """Rank exact aggregate evidence while retaining morphological recall."""
    aggregate = AGGREGATE_QUERY.search(query)

    if not aggregate:
        terms = _terms(query)
        documents = [_terms(row["atom"].content) for row in items]
        frequencies = Counter(word for doc in documents for word in doc)
        weights = {word: math.log1p(len(items) / frequencies[word])
                   for word in terms if frequencies[word]}
        total = sum(weights[t] for t in sorted(weights)) or 1

        def overlap(text):
            return sum(weights[t] for t in sorted(terms & _terms(text))) / total

        for item in items:
            match = overlap(item["atom"].content)
            item["relevance"] = 0.55 * match + 0.45 * max(0, item["score"])
            if match:
                item["relevance"] += 0
        return sorted(items, key=lambda row: (
            row["atom"].memory_type != "RULE",
            -row["relevance"],
            PRIORITY_RANK.get(row["atom"].priority, 9),
            -_recency(row["atom"], now),
            row["atom"].content,
        ))

    exact_terms = topics(_terms(query))
    broad_terms = stems(exact_terms)

    def exact_tokens(text):
        return _terms(text)

    def broad_tokens(text):
        return stems(_terms(text))

    # Keep exact query distinctions in the feature space, while using stemmed
    # matches as a fallback so inflections still retrieve relevant evidence.
    documents = [broad_tokens(row["atom"].content) for row in items]
    frequencies = Counter(word for doc in documents for word in doc)
    weights = {word: math.log1p(len(items) / frequencies[word])
               for word in broad_terms if frequencies[word]}
    total = sum(weights[t] for t in sorted(weights)) or 1

    def overlap(text):
        doc_exact = exact_tokens(text)
        doc_broad = broad_tokens(text)
        exact_matches = exact_terms & doc_exact
        broad_matches = broad_terms & doc_broad
        exact_weight = sum(weights.get(stems({t}).pop(), 0) for t in sorted(exact_matches))
        broad_weight = sum(weights[t] for t in sorted(broad_matches))
        # Reward original token identity, with stemmed overlap preserving recall.
        return min(1.0, (0.65 * exact_weight + 0.35 * broad_weight) / total)

    for item in items:
        text, bonus = item["atom"].content, 0
        text, bonus = evidence(item["atom"], overlap)
        item["excerpt"] = text
        match = overlap(text)
        item["relevance"] = 0.55 * match + 0.45 * max(0, item["score"])
        if match and item["atom"].is_confirmed:
            item["relevance"] += 0.08 * match
        if match or bonus < 0:
            item["relevance"] += bonus

    ranked = sorted(items, key=lambda row: (
        row["atom"].memory_type != "RULE",
        -row["relevance"],
        PRIORITY_RANK.get(row["atom"].priority, 9),
        -_recency(row["atom"], now),
        row["atom"].content,
    ))
    return evidence_order(ranked, broad_terms, weights, broad_tokens, top_k)


class RetrievalEngineV2:
    """V2 retrieval: ownership-scope, temporal-valid, active-filtered, ranked.

    Only returns atoms that are currently valid:
      is_active AND retention_status='ACTIVE' AND valid_from <= now
      AND (valid_until IS NULL OR valid_until > now)
      AND (expires_at IS NULL OR expires_at > now)
    plus user_id ownership. Negative (negated) atoms are flagged so readers
    treat them as "not true" rather than positive facts.
    """

    def __init__(self, db, vector_store: VectorStore, llm: LLMService,
                 now: datetime | None = None):
        self.db = db
        self.vector_store = vector_store
        self.llm = llm
        self.now = now or datetime.now(timezone.utc)
        self.last_log = None

    def retrieve(self, user_id: uuid.UUID, query: str, *,
                 top_k: int = 8,
                 session_id: uuid.UUID | None = None,
                 message_id: uuid.UUID | None = None):
        """Return list of {"atom": MemoryAtom, "score": float, ...}."""
        now = self.now

        # Filter before scoring. A vector hit alone never grants access.
        stmt = select(MemoryAtom).where(
            MemoryAtom.user_id == user_id,
            MemoryAtom.is_active.is_(True),
            MemoryAtom.retention_status == "ACTIVE",
            MemoryAtom.valid_from <= now,
        ).where(
            (MemoryAtom.valid_until.is_(None))
            | (MemoryAtom.valid_until > now)
        ).where(
            (MemoryAtom.expires_at.is_(None))
            | (MemoryAtom.expires_at > now)
        )
        all_active = list(self.db.scalars(stmt))

        if not all_active:
            from ..models import RetrievalLog
            self.last_log = RetrievalLog(
                session_id=session_id,
                message_id=message_id,
                query_text=query,
                retrieved_memory_ids=[],
                retrieval_reason="v2: ownership + temporal validity + active filter (no atoms)",
            )
            self.db.add(self.last_log)
            self.db.flush()
            return []

        try:
            qv = self.llm.embed([query])[0]
            scores = {str(v["memory_id"]): float(v["score"])
                      for v in self.vector_store.query(qv, top_k=max(1000, len(all_active)))}
        except Exception:
            # Lexical ranking still works while embeddings are unavailable.
            scores = {}

        is_task = any(k in query.lower() for k in TASK_KEYWORDS)
        latest = {}
        for atom in all_active:
            if atom.memory_type == "GOAL" and not is_task:
                continue
            if atom.memory_type not in {"RULE", "GOAL", "FACT", "PREFERENCE", "EVENT"}:
                continue
            # Events are cumulative. Distinct reports can share an attribute.
            slot = (atom.subject, atom.attribute,
                    atom.value if atom.memory_type == "EVENT" else None)
            if slot not in latest or latest[slot].valid_from < atom.valid_from:
                latest[slot] = atom
        candidates = [{"atom": a, "score": scores.get(str(a.memory_id), 0.0), "use_value": False}
                      for a in latest.values()]
        results = _rank(candidates, query, now, top_k)[:max(0, top_k)]

        retrieved_ids = []
        for r in results:
            r["atom"].access_count = (r["atom"].access_count or 0) + 1
            self.db.add(r["atom"])
            retrieved_ids.append(str(r["atom"].memory_id))

        from ..models import RetrievalLog
        self.last_log = RetrievalLog(
            session_id=session_id,
            message_id=message_id,
            query_text=query,
            retrieved_memory_ids=retrieved_ids,
            retrieval_reason="v2: ownership + temporal validity + active filter + lexical and vector relevance",
        )
        self.db.add(self.last_log)
        self.db.flush()
        return results
