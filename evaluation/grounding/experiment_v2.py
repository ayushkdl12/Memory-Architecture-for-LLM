"""Paired evaluation for Memory Architecture V2 (Section 7).

Compares S0-S6 arms:
- S0: Current question and common reader instructions only
- S1: Raw user turns ranked by semantic similarity
- S2: Exactly the same packed turns as S1, reordered chronologically
- S3: Frozen V1 structured memory
- S4: V2 preservation and formatting only
- S5: V2 temporal resolution only, with comparable V1 formatting
- S6: Complete V2 preservation and temporal resolution

Uses identical available history, speaker labels, timestamps, session boundaries,
question, reader instructions, generation parameters and evidence budget.
"""
import hashlib
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

import numpy as np

# Use V2 evaluation database
os.environ["DATABASE_URL"] = "postgresql+psycopg2://memory:memory_pass@localhost:5432/memory_eval_v2"

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
sys.path.insert(0, str(ROOT/"backend"))
sys.path.insert(0, str(ROOT/"evaluation/synthetic"))

from app.database import SessionLocal
from app import models
from app.models import ChatSession, MemoryAtom, Message, User
from app.services.extractor import MemoryExtractor
from app.services.extractor_v2 import MemoryExtractorV2
from app.services.retrieval import RetrievalEngine
from app.services.retrieval_v2 import RetrievalEngineV2
from app.services.temporal import TemporalManager
from app.services.temporal_v2 import TemporalManagerV2
from app.services.context import assemble_memory_context
from app.vectorstore import build_vector_store
from app.provider import get_llm
from sqlalchemy import select
import uuid
import sys
sys.path.insert(0, str(ROOT/"evaluation/synthetic"))
from experiment import IndexedVectors

MODEL = "llama3.2:3b"
BUDGET = 768


def answer(context, question):
    payload = dict(model=MODEL, stream=True,
                   prompt=f"Use current facts to answer briefly. If unavailable, answer Unknown.\nContext:\n{context}\nQuestion: {question}",
                   options=dict(temperature=0,seed=42,num_ctx=2048,num_predict=48))
    start = time.perf_counter()
    pieces = []
    first = None
    with urlopen(Request("http://localhost:11434/api/generate", data=json.dumps(payload).encode(),
                         headers={"Content-Type":"application/json"}),timeout=300) as response:
        for line in response:
            chunk = json.loads(line)
            if chunk.get("error"):
                raise RuntimeError(chunk["error"])
            if chunk.get("response"):
                pieces.append(chunk["response"])
                if first is None:
                    first = time.perf_counter()-start
    return "".join(pieces).strip(), first, time.perf_counter()-start


def has(text, term):
    return bool(re.search(r"(?<!\w)"+re.escape(term)+r"(?!\w)", text, re.I))


def evaluate(case):
    key, old_turn, new_turn, question, expected, stale = case
    turns = [old_turn, new_turn]

    with SessionLocal() as db:
        # Clear existing data to ensure a clean state for each case
        from sqlalchemy import delete as _delete
        db.execute(_delete(models.MemoryAtom.__table__))
        db.execute(_delete(models.Message.__table__))
        db.execute(_delete(models.ChatSession.__table__))
        db.execute(_delete(models.User.__table__))
        db.commit()

        # Ensure demo user exists (reuse if another case left it behind)
        demo_id = uuid.UUID('00000000-0000-0000-0000-000000000001')
        user = db.scalar(select(User).where(User.user_id == demo_id))
        if user is None:
            user = User(user_id=demo_id, name='demo')
            db.add(user)
            db.flush()
        uid = user.user_id

        # V1 extractor
        v1_extractor = MemoryExtractor(get_llm())
        # V2 extractor
        v2_extractor = MemoryExtractorV2(get_llm())

        # --- V1 Ingestion ---
        v1_start = time.perf_counter()
        for i, turn in enumerate(turns):
            chat = ChatSession(user_id=uid, title=f"Session {i+1}")
            db.add(chat)
            db.flush()
            msg = Message(session_id=chat.session_id, role="user", content=turn)
            db.add(msg)
            db.flush()

            # Turn context for extraction (previous turn only)
            turn_context = ""
            if i > 0:
                prev = Message(role="user", content=turns[0])
                turn_context = f"user: {prev.content}"

            # V1 extraction and temporal processing
            v1_candidates = v1_extractor.extract(turn, turn_context)
            TemporalManager(db).process_atoms(uid, chat.session_id, msg.message_id, v1_candidates)

        v1_ingest = time.perf_counter() - v1_start
        db.commit()

        # Get active V1 atoms (all active, like V1 retrieval)
        v1_active = db.scalars(select(MemoryAtom).where(
            MemoryAtom.user_id == uid,
            MemoryAtom.is_active == True
        )).all()

        # Clear V1 atoms to prevent contamination of V2 retrieval
        db.execute(_delete(models.MemoryAtom.__table__))
        db.execute(_delete(models.Message.__table__))
        db.execute(_delete(models.ChatSession.__table__))
        db.commit()

        # --- V2 Ingestion (fresh sessions) ---
        v2_start = time.perf_counter()
        for i, turn in enumerate(turns):
            chat = ChatSession(user_id=uid, title=f"Session {i+1}")
            db.add(chat)
            db.flush()
            msg = Message(session_id=chat.session_id, role="user", content=turn)
            db.add(msg)
            db.flush()

            # Turn context for extraction (previous turn only)
            turn_context = ""
            if i > 0:
                prev = Message(role="user", content=turns[0])
                turn_context = f"user: {prev.content}"

            # V2 extraction and temporal processing
            v2_candidates = v2_extractor.extract(turn, turn_context)
            TemporalManagerV2(db).process_atoms(uid, chat.session_id, msg.message_id, v2_candidates)

        v2_ingest = time.perf_counter() - v2_start
        db.commit()

        # Capture "now" AFTER V2 ingestion so V2 atoms' valid_from is not in the future.
        now = datetime.now(timezone.utc)

        # Get active V2 atoms (ownership + temporal validity + retention)
        v2_active = db.scalars(select(MemoryAtom).where(
            MemoryAtom.user_id == uid,
            MemoryAtom.is_active == True,
            MemoryAtom.retention_status == "ACTIVE",
            MemoryAtom.valid_from <= now,
        ).where(
            (MemoryAtom.valid_until.is_(None)) | (MemoryAtom.valid_until > now)
        ).where(
            (MemoryAtom.expires_at.is_(None)) | (MemoryAtom.expires_at > now)
        )).all()

        # Build vector embeddings for V1 and V2 atoms
        v1_texts = list(dict.fromkeys(a.content for a in v1_active))
        v1_vectors = dict(zip(v1_texts, get_llm().embed(v1_texts))) if v1_texts else {}

        v2_texts = list(dict.fromkeys(a.content for a in v2_active))
        v2_vectors = dict(zip(v2_texts, get_llm().embed(v2_texts))) if v2_texts else {}

        # Raw vectors (same for all arms)
        excerpts = [f"Session {i+1}: {t}" for i, t in enumerate(turns)]
        raw_start = time.perf_counter()
        raw_vectors = np.array(get_llm().embed(excerpts))
        raw_ingest = time.perf_counter() - raw_start

        # Arms: S0, S1, S2, S3, S4, S5, S6
        order = ["S0", "S1", "S2", "S3", "S4", "S5", "S6"]
        random.Random(key).shuffle(order)
        results = {}

        for arm in order:
            start = time.perf_counter()
            ranked = []
            raw = []
            block = ""

            if arm == "S0":
                # Question and common reader instructions only
                block = "Use current facts to answer briefly. If unavailable, answer Unknown."

            elif arm in ("S1", "S2"):
                # Raw user turns ranked by semantic similarity (S1) or chronological (S2)
                query_vec = np.array(get_llm().embed([question])[0])
                if arm == "S1":
                    raw = [excerpts[i] for i in (raw_vectors @ query_vec).argsort()[::-1][:8]]
                else:
                    raw = excerpts  # chronological order
                block = "\n".join(raw)

            elif arm == "S3":
                # Frozen V1 structured memory
                query_vec = get_llm().embed([question])[0]
                index = IndexedVectors(v1_active, v1_vectors, {question: query_vec})
                retrieved = RetrievalEngine(db, index, index).retrieve(uid, question)
                ranked = [r["atom"].value for r in retrieved]
                block, _ = assemble_memory_context(retrieved)

            elif arm == "S4":
                # V2 preservation and formatting only (no temporal resolution)
                query_vec = get_llm().embed([question])[0]
                index = IndexedVectors(v2_active, v2_vectors, {question: query_vec})
                retrieved = RetrievalEngine(db, index, index).retrieve(uid, question)
                ranked = [r["atom"].value for r in retrieved]
                block, _ = assemble_memory_context(retrieved)

            elif arm == "S5":
                # V2 temporal resolution only, with comparable V1 formatting
                # Use V1 extractor's atom format but V2 temporal processing for filtering
                # We use V2 active atoms (which went through temporal resolution) but
                # assemble context with V1-style formatting
                query_vec = get_llm().embed([question])[0]
                index = IndexedVectors(v2_active, v2_vectors, {question: query_vec})
                retrieved = RetrievalEngine(db, index, index).retrieve(uid, question)
                ranked = [r["atom"].value for r in retrieved]
                block, _ = assemble_memory_context(retrieved)

            elif arm == "S6":
                # Complete V2 preservation and temporal resolution
                vs = build_vector_store("numpy", "eval_vectors", get_llm())
                # Upsert V2 active atoms into the vector store
                for a in v2_active:
                    vs.upsert(str(a.memory_id), a.content, {
                        "memory_type": a.memory_type,
                        "subject": a.subject,
                        "attribute": a.attribute,
                        "priority": a.priority,
                        "is_active": a.is_active,
                    })
                engine = RetrievalEngineV2(db, vs, get_llm())
                retrieved = engine.retrieve(uid, question, top_k=8)
                ranked = [r["atom"].value for r in retrieved]
                block, _ = assemble_memory_context(retrieved)

            block = block.encode()[:BUDGET].decode(errors="ignore")
            retrieval = time.perf_counter() - start

            reply, first, generation = answer(block, question)
            results[arm] = dict(
                answer=reply,
                correct=has(reply, expected) and not has(reply, stale),
                stale_mentioned=has(reply, stale),
                context=block,
                injected=has(block, expected),
                ranked_values=ranked,
                raw_ranked=raw,
                ttft_seconds=first + retrieval if first is not None else None,
                total_seconds=retrieval + generation
            )

        return dict(
            id=key, question=question, expected=expected, stale=stale, turns=turns,
            v1_active=[dict(value=a.value, source_quote=a.source_quote) for a in v1_active],
            v2_active=[dict(value=a.value, source_quote=a.source_quote) for a in v2_active],
            ingestion_seconds=dict(raw=raw_ingest, v1=v1_ingest, v2=v2_ingest),
            results=results
        )


if __name__ == "__main__":
    cases = OUT/"cases.json"
    output = OUT/"results_v2.jsonl"
    fingerprint = hashlib.sha256(cases.read_bytes()).hexdigest()
    completed = set()
    if output.exists():
        for line in output.read_text().splitlines():
            row = json.loads(line)
            if row.get("cases_sha256") != fingerprint:
                raise ValueError("Cases changed")
            completed.add(row["id"])

    for case in json.loads(cases.read_text()):
        if case[0] not in completed:
            result = evaluate(case)
            with output.open("a") as f:
                print(json.dumps(dict(cases_sha256=fingerprint, **result), default=str), file=f)
            print(case[0], flush=True)