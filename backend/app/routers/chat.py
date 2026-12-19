from __future__ import annotations

from datetime import datetime, timezone
import json

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from ..database import SessionLocal
from ..demo import get_or_create_demo_user
from ..services.chat_memory import atom_item, vector_context
from ..models import ChatMemoryTrace, ChatSession, MemoryAtom, Message, UserSettings
from ..schemas import ChatRequest
from .. import provider
from ..services.context_v2 import assemble_v2_context
from ..services.context import assemble_memory_context, build_system_prompt
from ..services.extractor import MemoryExtractor, is_withdrawal
from ..services.extractor_v2 import MemoryExtractorV2
from ..services.retrieval import RetrievalEngine
from ..services.retrieval_v2 import RetrievalEngineV2
from ..services.temporal import TemporalManager
from ..services.temporal_v2 import TemporalManagerV2

router = APIRouter(prefix="/api/chat", tags=["chat"])


def _sse(obj: dict) -> str:
    return f"data: {json.dumps(obj, default=str)}\n\n"


@router.post("")
def chat(body: ChatRequest) -> StreamingResponse:
    def gen():
        db = SessionLocal()
        try:
            user = get_or_create_demo_user(db)

            # --- resolve session -------------------------------------------------
            if body.session_id:
                session = db.get(ChatSession, body.session_id)
                if session is None or session.user_id != user.user_id:
                    yield _sse({"type": "error", "message": "session not found"})
                    return
            else:
                session = ChatSession(
                    user_id=user.user_id, title=(body.text[:40] or "New chat")
                )
                db.add(session)
                db.flush()
            yield _sse({"type": "session", "session_id": str(session.session_id)})

            # store the user turn ------------------------------------------------
            user_msg = Message(
                session_id=session.session_id, role="user", content=body.text
            )
            db.add(user_msg)
            db.flush()
            user_text = body.text

            memory_block = ""
            candidates, created, included, retrieved = [], [], [], []
            if body.memory_mode == "vector":
                memory_block, candidates = vector_context(db, session.session_id, user_msg, provider.get_llm())
            elif body.memory_mode == "architecture":
                # Stale user-set expiries take effect at the start of every turn, then the
                # lightweight retention pass archives stale EVENTs, low-scoring
                # atoms, and atoms of conversations that have gone idle. Resuming
                # this session reactivates its idle-archived atoms first.
                from ..services.retention import (
                    archive_idle_sessions,
                    auto_archive,
                    expire_due_atoms,
                    reactivate_session_atoms,
                )
                from ..provider import get_vector_store as _get_vs

                vs_ = _get_vs()
                reactivated = reactivate_session_atoms(db, session.session_id)
                for row in db.scalars(
                    select(MemoryAtom).where(MemoryAtom.memory_id.in_(
                        [a.memory_id for a in reactivated]))
                ).all():
                    vs_.upsert(
                        str(row.memory_id),
                        row.content,
                        {
                            "memory_type": row.memory_type,
                            "subject": row.subject,
                            "attribute": row.attribute,
                            "priority": row.priority,
                            "is_active": row.is_active,
                        },
                    )
                expired = expire_due_atoms(db)
                archived = auto_archive(db)
                idle_archived = archive_idle_sessions(
                    db, exclude_session_id=session.session_id
                )
                for gone in [*expired, *archived, *idle_archived]:
                    vs_.delete(str(gone.memory_id))

                # 1. memory extraction ------------------------------------------------
                turn_context = "\n".join(
                    f"{t.role}: {t.content}" for t in body.history[-6:]
                )
                atoms = MemoryExtractor(provider.get_llm()).extract(
                    body.text, turn_context, expires_at=body.expires_at
                )

                # 3. temporal fact tracking --------------------------------------------
                tm = TemporalManager(db)
                withdrawn_id = None
                if is_withdrawal(body.text):
                    previous_id = db.scalar(select(Message.message_id).where(
                        Message.session_id == session.session_id,
                        Message.role == "user",
                        Message.message_id != user_msg.message_id,
                    ).order_by(Message.created_at.desc(), Message.message_id.desc()).limit(1))
                    withdrawn_id = tm.withdraw_previous(user.user_id, body.text, previous_id)
                created = tm.process_atoms(
                    user.user_id, session.session_id, user_msg.message_id, atoms
                )
                db.commit()

                # embed new atoms, drop embeddings of closed versions ----------------
                vs = provider.get_vector_store()
                if withdrawn_id:
                    vs.delete(str(withdrawn_id))
                ids = [c.memory_id for c in created]
                rows = (
                    db.scalars(select(MemoryAtom).where(MemoryAtom.memory_id.in_(ids))).all()
                    if ids
                    else []
                )
                for row in rows:
                    vs.upsert(
                        str(row.memory_id),
                        row.content,
                        {
                            "memory_type": row.memory_type,
                            "subject": row.subject,
                            "attribute": row.attribute,
                            "priority": row.priority,
                            "is_active": row.is_active,
                        },
                    )
                for c in created:
                    if c.closed_memory_id:
                        vs.delete(str(c.closed_memory_id))

                # 5. retrieval (semantic + active filter + priority) ------------------
                engine = RetrievalEngine(db, vs, provider.get_llm())
                retrieved = engine.retrieve(
                    user.user_id,
                    user_text,
                    top_k=8,
                    session_id=session.session_id,
                    message_id=user_msg.message_id,
                )
                memory_block, included = assemble_memory_context(retrieved)
                engine.last_log.injected_memory_ids = [str(r["atom"].memory_id) for r in included]
                db.commit()

                candidates = [dict(atom_item(r["atom"]), score=float(r["score"])) for r in retrieved]

            elif body.memory_mode == "architecture_v2":
                # Memory Architecture V2: information preservation + temporal
                # conflict resolution. Keeps V1 behaviour untouched behind a
                # switch (Section 5 of memory-v2.md).
                from ..services.retention import (
                    archive_idle_sessions,
                    auto_archive,
                    expire_due_atoms,
                    reactivate_session_atoms,
                )
                from ..provider import get_vector_store as _get_vs

                vs_ = _get_vs()
                reactivated = reactivate_session_atoms(db, session.session_id)
                for row in db.scalars(
                    select(MemoryAtom).where(MemoryAtom.memory_id.in_(
                        [a.memory_id for a in reactivated]))
                ).all():
                    vs_.upsert(
                        str(row.memory_id),
                        row.content,
                        {
                            "memory_type": row.memory_type,
                            "subject": row.subject,
                            "attribute": row.attribute,
                            "priority": row.priority,
                            "is_active": row.is_active,
                        },
                    )
                expired = expire_due_atoms(db)
                archived = auto_archive(db)
                idle_archived = archive_idle_sessions(
                    db, exclude_session_id=session.session_id
                )
                for gone in [*expired, *archived, *idle_archived]:
                    vs_.delete(str(gone.memory_id))

                # 1. V2 memory extraction (information preservation)
                turn_context = "\n".join(
                    f"{t.role}: {t.content}" for t in body.history[-6:]
                )
                atoms = MemoryExtractorV2(provider.get_llm()).extract(
                    body.text, turn_context, expires_at=body.expires_at
                )

                # 3. V2 temporal fact tracking (conflict resolution)
                tm = TemporalManagerV2(db)
                withdrawn_id = None
                if is_withdrawal(body.text):
                    previous_id = db.scalar(select(Message.message_id).where(
                        Message.session_id == session.session_id,
                        Message.role == "user",
                        Message.message_id != user_msg.message_id,
                    ).order_by(Message.created_at.desc(), Message.message_id.desc()).limit(1))
                    withdrawn_id = tm.withdraw_previous(
                        user.user_id, body.text, previous_id
                    )
                created = tm.process_atoms(
                    user.user_id, session.session_id, user_msg.message_id, atoms
                )
                db.commit()

                # embed new atoms, drop embeddings of closed versions
                vs = provider.get_vector_store()
                if withdrawn_id:
                    vs.delete(str(withdrawn_id))
                ids = [c.memory_id for c in created]
                rows = (
                    db.scalars(select(MemoryAtom).where(MemoryAtom.memory_id.in_(ids))).all()
                    if ids
                    else []
                )
                for row in rows:
                    vs.upsert(
                        str(row.memory_id),
                        row.content,
                        {
                            "memory_type": row.memory_type,
                            "subject": row.subject,
                            "attribute": row.attribute,
                            "priority": row.priority,
                            "is_active": row.is_active,
                        },
                    )
                for c in created:
                    if c.closed_memory_id:
                        vs.delete(str(c.closed_memory_id))

                # 5. V2 retrieval (ownership + temporal validity + active filter + priority)
                engine = RetrievalEngineV2(db, vs, provider.get_llm())
                retrieved = engine.retrieve(
                    user.user_id,
                    user_text,
                    top_k=8,
                    session_id=session.session_id,
                    message_id=user_msg.message_id,
                )
                memory_block, included = assemble_v2_context(retrieved, user_text)
                if engine.last_log is not None:
                    engine.last_log.injected_memory_ids = [
                        str(r["atom"].memory_id) for r in included
                    ]
                db.commit()

                candidates = [dict(atom_item(r["atom"]), score=float(r["score"])) for r in retrieved]

            # 6. web search (optional live context, with citations) ---------------
            from ..config import settings as app_settings
            from ..services.websearch import should_search

            web_block = ""
            if body.memory_mode == "architecture" and app_settings.web_search_enabled and should_search(user_text):
                try:
                    search_results = provider.get_search_service().search(user_text)
                except Exception:
                    search_results = []
                if search_results:
                    from ..models import SearchLog

                    db.add(
                        SearchLog(
                            session_id=session.session_id,
                            message_id=user_msg.message_id,
                            query_text=user_text,
                            results=[r.to_dict() for r in search_results],
                        )
                    )
                    db.commit()
                    yield _sse({"type": "search", "count": len(search_results)})
                    web_block = provider.get_search_service().format_context(
                        search_results
                    )

            settings_row = db.get(UserSettings, user.user_id)
            instructions = settings_row.custom_instructions if settings_row else ""
            system = build_system_prompt(instructions)
            if memory_block:
                system += "\n" + memory_block
            if web_block:
                system += "\n\n" + web_block

            # 9. LLM response generation (streamed) --------------------------------
            turns = [{"role": t.role, "content": t.content} for t in body.history] if body.memory_mode == "architecture" else []
            stream = provider.get_llm().stream_chat(
                system=system, turns=turns, new_user_text=user_text
            )
            pieces: list[str] = []
            for chunk in stream:
                txt = getattr(chunk, "text", None) or ""
                if txt:
                    pieces.append(txt)
                    yield _sse({"type": "delta", "delta": txt})

            reply = "".join(pieces)
            asst = Message(
                session_id=session.session_id, role="assistant", content=reply
            )
            db.add(ChatMemoryTrace(message_id=user_msg.message_id, mode=body.memory_mode, candidates=candidates, context=memory_block))
            db.add(asst)
            session.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(asst)

            yield _sse(
                {
                    "type": "done",
                    "message_id": str(asst.message_id),
                    "atoms_created": sum(1 for c in created if c.action.startswith(("INSERT","UPDATE"))),
                    "atoms_reinforced": sum(1 for c in created if c.action == "REINFORCE"),
                    "memory_mode": body.memory_mode,
                    "memory_context_count": sum(r["injected"] for r in candidates) if body.memory_mode == "vector" else len(included),
                    "candidate_ids": [r["id"] for r in candidates],
                    "injected_ids": [r["id"] for r in candidates if r.get("injected")] if body.memory_mode == "vector" else [str(r["atom"].memory_id) for r in included],
                    "retrieved": [
                        {
                            "kind": "memory",
                            "subject": r["atom"].subject,
                            "attribute": r["atom"].attribute,
                            "value": r["atom"].value[:60],
                            "expires_at": (
                                r["atom"].expires_at.isoformat()
                                if r["atom"].expires_at else None
                            ),
                        }
                        for r in included
                        if "atom" in r
                    ],
                }
            )
        except Exception as exc:  # keep SSE alive on errors
            yield _sse({"type": "error", "message": str(exc)})
        finally:
            db.close()

    return StreamingResponse(gen(), media_type="text/event-stream")