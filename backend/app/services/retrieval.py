"""Retrieval engine.

Five-stage pipeline (proposal Section 4.6):

  1. Semantic pre-retrieval  -> vector store top-k candidates
  2. Active status filter    -> is_active AND valid_until IS NULL
  3. Type-relevance filter   -> RULE always; GOAL on task queries; rest by score
  4. Priority ranking        -> CRITICAL > HIGH > MEDIUM > LOW
  5. Context assembly        -> (done by ContextBuilder)
"""
from __future__ import annotations

import math
import re
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import MemoryAtom, RetrievalLog
from ..vectorstore import VectorStore
from .llm import LLMService
from .extractor import _canon_attribute

PRIORITY_RANK = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}

TASK_KEYWORDS = ("task", "goal", "objective", "todo", "plan", "finish", "complete",
                 "deadline", "progress", "next")

RECENCY_HALF_LIFE_DAYS = 30.0


def _recency(atom: MemoryAtom, now: datetime) -> float:
    """Decay by age of valid_from; fresher facts rank higher (0..1)."""
    age = max(0.0, (now - atom.valid_from).total_seconds() / 86400.0)
    return math.exp(-age / RECENCY_HALF_LIFE_DAYS)


def _focus_personal_lookup(query: str, candidates: list[dict]) -> list[dict]:
    """Narrow simple single-property lookups only when an exact owner and slot exist."""
    text = query.casefold().strip().rstrip("?")
    if not re.search(r"\b(?:my|i)\b", text) or re.search(
        r"\b(?:and|or|previous|former|old|was|were|did|before|last|compare)\b|['’]s|[,?;]", text
    ):
        return candidates
    # Only focus when removing the question frame leaves exactly one slot.
    words = re.sub(r"\b(?:what|who|which|is|are|my|do|i|prefer|favou?rite|called|named|current)\b", " ", text)
    attribute = _canon_attribute(words)
    matches = [item for item in candidates
               if item["atom"].subject == "user"
               and item["atom"].memory_type in {"FACT", "PREFERENCE"}
               and item["atom"].attribute == attribute]
    if len(matches) != 1:
        return candidates
    rules = [item for item in candidates if item["atom"].memory_type == "RULE"]
    return rules + [dict(matches[0], direct_lookup=True)]


class RetrievalEngine:
    def __init__(self, db: Session, vector_store: VectorStore, llm: LLMService):
        self.db = db
        self.vector_store = vector_store
        self.llm = llm
        self.last_log: RetrievalLog | None = None

    def retrieve(
        self,
        user_id: uuid.UUID,
        query: str,
        *,
        top_k: int = 8,
        session_id: uuid.UUID | None = None,
        message_id: uuid.UUID | None = None,
    ) -> list[dict]:
        """Return list of {"atom": MemoryAtom, "score": float}."""
        # 1. Semantic pre-retrieval
        try:
            qv = self.llm.embed([query])[0]
        except Exception:
            qv = None
        candidates = (
            self.vector_store.query(qv, top_k=top_k, user_id=str(user_id))
            if qv is not None else []
        )

        # Optional cosine threshold: drop clearly irrelevant candidates so the
        # model's context is not wasted (R.4.4).
        min_score = settings.retrieval_min_score
        if min_score > 0:
            candidates = [c for c in candidates if c.get("score", 0.0) >= min_score]

        atom_ids: list[uuid.UUID] = []
        for c in candidates:
            cid = c.get("memory_id")
            if isinstance(cid, str) and cid.startswith("doc:"):
                continue
            try:
                atom_ids.append(uuid.UUID(str(cid)))
            except (TypeError, ValueError):
                continue

        # 2. Active-status filter for memory atoms (R.4.2 / R.4.3)
        active: dict[str, MemoryAtom] = {}
        if atom_ids:
            active = {
                str(a.memory_id): a
                for a in self.db.scalars(
                    select(MemoryAtom).where(
                        MemoryAtom.memory_id.in_(atom_ids),
                        MemoryAtom.user_id == user_id,
                        MemoryAtom.is_active.is_(True),
                        MemoryAtom.valid_until.is_(None),
                    )
                ).all()
            }

        results: list[dict] = []
        for c in candidates:
            cid = c.get("memory_id")
            if isinstance(cid, str) and cid.startswith("doc:"):
                continue
            atom = active.get(str(cid))
            if atom is not None:
                results.append({"atom": atom, "score": c.get("score", 0.0)})

        candidate_ids = {r["atom"].memory_id for r in results}
        rules = self.db.scalars(select(MemoryAtom).where(
            MemoryAtom.user_id == user_id, MemoryAtom.memory_type == "RULE",
            MemoryAtom.is_active.is_(True), MemoryAtom.valid_until.is_(None),
        ))
        results.extend({"atom": rule, "score": 0.0} for rule in rules if rule.memory_id not in candidate_ids)

        # 3. Type-relevance filter (R.4.4)
        is_task = any(k in query.lower() for k in TASK_KEYWORDS)
        kept: list[dict] = []
        for r in results:
            t = r["atom"].memory_type
            if t == "RULE":
                kept.append(r)                       # always included
            elif t == "GOAL" and is_task:
                kept.append(r)
            elif t in ("FACT", "PREFERENCE", "EVENT"):
                kept.append(r)                        # decided by semantic score
            # GOAL on non-task queries -> dropped

        kept = _focus_personal_lookup(query, kept)

        # 4. Priority + recency + score ranking (R.4.4)
        now = datetime.now(timezone.utc)
        kept.sort(
            key=lambda r: (
                r["atom"].memory_type != "RULE",
                PRIORITY_RANK.get(r["atom"].priority, 9),
                -_recency(r["atom"], now),
                -r["score"],
            )
        )

        # Track access frequency for retention scoring.
        retrieved_ids: list[str] = []
        for r in kept:
            r["atom"].access_count += 1
            self.db.add(r["atom"])
            retrieved_ids.append(str(r["atom"].memory_id))

        # 5. Log the retrieval event (R.6.2).
        self.last_log = RetrievalLog(
            session_id=session_id,
            message_id=message_id,
            query_text=query,
            retrieved_memory_ids=retrieved_ids,
            retrieval_reason="semantic + standing rules + active filter + priority rank",
        )
        self.db.add(self.last_log)
        self.db.flush()
        return kept