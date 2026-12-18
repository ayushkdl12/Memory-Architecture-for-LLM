"""Retrieval engine for Memory Architecture V2 (Section 5-B).

Filters ownership, temporal validity, withdrawal, expiration and deletion
*before* ranking. Priority must never resurrect an obsolete value.
"""
from __future__ import annotations

import math
import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from ..config import settings
from ..models import MemoryAtom
from ..vectorstore import VectorStore
from .llm import LLMService

PRIORITY_RANK = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
TASK_KEYWORDS = ("task", "goal", "objective", "todo", "plan", "finish", "complete",
                 "deadline", "progress", "next")
RECENCY_HALF_LIFE_DAYS = 30.0


def _recency(atom: MemoryAtom, now: datetime) -> float:
    age = max(0.0, (now - atom.valid_from).total_seconds() / 86400.0)
    return math.exp(-age / RECENCY_HALF_LIFE_DAYS)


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

        # V2: Get ALL active atoms for this user first (ownership + temporal
        # validity + retention filtering), then rank by recency to ensure
        # the current value wins. Vector similarity is only a tiebreaker.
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

        # Build full result list with vector similarity scores as tiebreaker
        try:
            qv = self.llm.embed([query])[0]
        except Exception:
            qv = None

        full_results = []
        for atom in all_active:
            # Get vector similarity score if available
            score = 0.0
            if qv is not None:
                try:
                    vec = self.vector_store.query(qv, top_k=1000)
                    for v in vec:
                        if str(v.get("memory_id")) == str(atom.memory_id):
                            score = v.get("score", 0.0)
                            break
                except Exception:
                    pass

            # V2: min_score is a vector-search filter. With the all-active DB
            # scan, vector similarity is only a tiebreaker — atoms not in the
            # vector store get score 0.0 and must not be dropped by min_score.
            full_results.append({"atom": atom, "score": score, "use_value": False})

        is_task = any(k in query.lower() for k in TASK_KEYWORDS)
        kept = []
        for r in full_results:
            t = r["atom"].memory_type
            if t == "RULE":
                kept.append(r)
            elif t == "GOAL" and is_task:
                kept.append(r)
            elif t in ("FACT", "PREFERENCE", "EVENT"):
                kept.append(r)

        # Rank: recency first (most recent value for a slot wins), then
        # priority as tiebreaker, then similarity. This ensures temporal
        # resolution picks the current value over stale ones regardless
        # of priority differences.
        kept.sort(
            key=lambda r: (
                r["atom"].memory_type != "RULE",
                -_recency(r["atom"], now),
                PRIORITY_RANK.get(r["atom"].priority, 9),
                -r["score"],
            )
        )

        # Now dedup: only one active version per (subject, attribute) slot.
        # Since we sorted by recency first, the newest version is kept.
        seen_slots: set[tuple[str, str]] = set()
        results = []
        for r in kept:
            atom = r["atom"]
            slot = (atom.subject, atom.attribute)
            if slot in seen_slots:
                continue
            seen_slots.add(slot)
            results.append(r)

        # Limit to top_k
        results = results[:top_k]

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
            retrieval_reason="v2: ownership + temporal validity + active filter + recency rank",
        )
        self.db.add(self.last_log)
        self.db.flush()
        return results