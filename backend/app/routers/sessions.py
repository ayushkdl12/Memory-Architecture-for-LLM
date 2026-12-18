from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..auth import current_user_id, get_or_create_user
from ..database import get_db
from ..models import ChatSession, Message
from ..schemas import ComparisonRequest, MessageOut, SessionCreate, SessionOut

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


def _get_session(db: Session, session_id: uuid.UUID, user_id: uuid.UUID) -> ChatSession:
    sess = db.get(ChatSession, session_id)
    if sess is None or sess.user_id != user_id:
        raise HTTPException(status_code=404, detail="session not found")
    return sess


@router.get("", response_model=list[SessionOut])
def list_sessions(db: Session = Depends(get_db),
                  user_id: uuid.UUID = Depends(current_user_id)):
    get_or_create_user(db, user_id)
    db.commit()
    rows = db.scalars(
        select(ChatSession)
        .where(ChatSession.user_id == user_id)
        .order_by(ChatSession.updated_at.desc())
    ).all()
    return rows


@router.post("", response_model=SessionOut)
def create_session(body: SessionCreate, db: Session = Depends(get_db),
                   user_id: uuid.UUID = Depends(current_user_id)):
    user = get_or_create_user(db, user_id)
    sess = ChatSession(user_id=user.user_id, title=body.title or "New chat")
    db.add(sess)
    db.commit()
    db.refresh(sess)
    return sess


@router.get("/{session_id}", response_model=dict)
def get_session(session_id: uuid.UUID, db: Session = Depends(get_db),
                user_id: uuid.UUID = Depends(current_user_id)):
    sess = _get_session(db, session_id, user_id)
    msgs = db.scalars(
        select(Message)
        .where(Message.session_id == session_id)
        .order_by(Message.created_at)
    ).all()
    return {
        "session": SessionOut.model_validate(sess),
        "messages": [MessageOut.model_validate(m) for m in msgs],
    }


@router.patch("/{session_id}", response_model=SessionOut)
def rename_session(session_id: uuid.UUID, title: str, db: Session = Depends(get_db),
                   user_id: uuid.UUID = Depends(current_user_id)):
    sess = _get_session(db, session_id, user_id)
    sess.title = title
    db.commit()
    db.refresh(sess)
    return sess


@router.delete("/{session_id}", status_code=204)
def delete_session(session_id: uuid.UUID, db: Session = Depends(get_db),
                   user_id: uuid.UUID = Depends(current_user_id)):
    sess = _get_session(db, session_id, user_id)
    db.delete(sess)
    db.commit()


@router.post("/{session_id}/touch", status_code=204)
def touch_session(session_id: uuid.UUID, db: Session = Depends(get_db),
                  user_id: uuid.UUID = Depends(current_user_id)):
    sess = _get_session(db, session_id, user_id)
    db.execute(
        update(ChatSession)
        .where(ChatSession.session_id == sess.session_id)
        .values(updated_at=datetime.now(timezone.utc))
    )
    db.commit()


@router.get("/{session_id}/memory-view")
def session_memory_view(session_id: uuid.UUID, mode: Literal["none", "vector", "architecture"],
                        db: Session = Depends(get_db),
                        user_id: uuid.UUID = Depends(current_user_id)):
    from ..models import ChatMemoryTrace, MemoryAtom, RetrievalLog
    from ..services.chat_memory import session_chunks, atom_item

    session = _get_session(db, session_id, user_id)
    if session.user_id != user_id:
        raise HTTPException(status_code=404, detail="session not found")
    stored = []
    if mode == "vector":
        stored = session_chunks(db, session_id)
    elif mode == "architecture":
        stored = [atom_item(a) for a in db.scalars(select(MemoryAtom).where(
            MemoryAtom.user_id == session.user_id, MemoryAtom.session_id == session_id,
            MemoryAtom.is_active.is_(True), MemoryAtom.valid_until.is_(None)).order_by(MemoryAtom.created_at))]
    latest = db.execute(select(ChatMemoryTrace, Message.content).join(Message).where(
        Message.session_id == session_id, ChatMemoryTrace.mode == mode).order_by(Message.created_at.desc()).limit(1)).first()
    query, candidates, context = None, [], None
    if latest:
        trace, query = latest
        candidates, context = trace.candidates, trace.context
    elif mode == "architecture":
        old = db.scalar(select(RetrievalLog).where(RetrievalLog.session_id == session_id).order_by(RetrievalLog.created_at.desc()).limit(1))
        if old:
            query = old.query_text
            for mid in old.retrieved_memory_ids:
                atom = db.get(MemoryAtom, uuid.UUID(mid))
                if atom and atom.user_id == session.user_id:
                    candidates.append(atom_item(atom))
    return dict(stored=stored, candidates=candidates, query=query, context=context)


@router.post("/{session_id}/compare")
def compare_session(session_id: uuid.UUID, body: ComparisonRequest, db: Session = Depends(get_db),
                    user_id: uuid.UUID = Depends(current_user_id)):
    from ..provider import get_llm
    from ..services.comparison import compare

    session = _get_session(db, session_id, user_id)
    if session.user_id != user_id:
        raise HTTPException(status_code=404, detail="session not found")
    try:
        return compare(db, session_id, body.question, get_llm())
    finally:
        db.rollback()
