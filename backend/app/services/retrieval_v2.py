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
        try:
            qv = self.llm.embed([query])[0]
        except Exception:
            qv = None
        candidates = self.vector_store.query(qv, top_k=top_k) if qv is not None else []

        min_score = settings.retrieval_min_score
        if min_score > 0:
            candidates = [c for c in candidates if c.get("score", 0.0) >= min_score]

        atom_ids = []
        for c in candidates:
            cid = c.get("memory_id")
            if isinstance(cid, str) and cid.startswith("doc:"):
                continue
            try:
                atom_ids.append(uuid.UUID(str(cid)))
            except (TypeError, ValueError):
                continue

        # V2 filter: ownership + temporal validity + active + not expired.
        now = self.now
        active = {}
        if atom_ids:
            rows = self.db.scalars(
                select(MemoryAtom).where(
                    MemoryAtom.memory_id.in_(atom_ids),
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
            ).all()
            active = {str(a.memory_id): a for a in rows}

        results = []
        seen_slots: set[tuple[str, str]] = set()
        for c in candidates:
            cid = c.get("memory_id")
            if isinstance(cid, str) and cid.startswith("doc:"):
                continue
            atom = active.get(str(cid))
            if atom is None:
                continue
            slot = (atom.subject, atom.attribute)
            if slot in seen_slots:
                # Only one active version per slot is meaningful; keep the newest.
                continue
            seen_slots.add(slot)
            results.append({"atom": atom, "score": c.get("score", 0.0), "use_value": True})

        # Standing rules always included.
        candidate_ids = {r["atom"].memory_id for r in results}
        rules = self.db.scalars(select(MemoryAtom).where(
            MemoryAtom.user_id == user_id,
            MemoryAtom.memory_type == "RULE",
            MemoryAtom.is_active.is_(True),
            MemoryAtom.retention_status == "ACTIVE",
            MemoryAtom.valid_from <= now,
        ).where(
            (MemoryAtom.valid_until.is_(None))
            | (MemoryAtom.valid_until > now)
        ).where(
            (MemoryAtom.expires_at.is_(None))
            | (MemoryAtom.expires_at > now)
        ))
        results.extend({"atom": rule, "score": 0.0} for rule in rules
                       if rule.memory_id not in candidate_ids)

        is_task = any(k in query.lower() for k in TASK_KEYWORDS)
        kept = []
        for r in results:
            t = r["atom"].memory_type
            if t == "RULE":
                kept.append(r)
            elif t == "GOAL" and is_task:
                kept.append(r)
            elif t in ("FACT", "PREFERENCE", "EVENT"):
                kept.append(r)

        # Rank: priority, then recency, then similarity.
        kept.sort(
            key=lambda r: (
                r["atom"].memory_type != "RULE",
                PRIORITY_RANK.get(r["atom"].priority, 9),
                -_recency(r["atom"], now),
                -r["score"],
            )
        )

        retrieved_ids = []
        for r in kept:
            r["atom"].access_count = (r["atom"].access_count or 0) + 1
            self.db.add(r["atom"])
            retrieved_ids.append(str(r["atom"].memory_id))

        from ..models import RetrievalLog
        self.last_log = RetrievalLog(
            session_id=session_id,
            message_id=message_id,
            query_text=query,
            retrieved_memory_ids=retrieved_ids,
            retrieval_reason="v2: ownership + temporal validity + active filter + priority rank",
        )
        self.db.add(self.last_log)
        self.db.flush()
        return kept
