from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth import current_user_id, get_or_create_user
from ..database import get_db
from ..models import (
    ChatSession,
    FactVersion,
    MemoryAtom,
    Message,
    RetentionLog,
    RetrievalLog,
)
from ..schemas import (
    AtomIn,
    AtomOut,
    AtomUpdate,
    DashboardSummary,
    FactVersionOut,
    RetentionLogOut,
    RetentionSweepRequest,
    RetentionSweepResult,
    RetrievalLogOut,
)
from ..services.retention import RetentionManager, purge_expired_archives
from ..services.temporal import TemporalManager

router = APIRouter(prefix="/api/memory", tags=["memory"])


def _owned_atom(db: Session, memory_id: uuid.UUID, user_id: uuid.UUID) -> MemoryAtom:
    row = db.get(MemoryAtom, memory_id)
    if row is None or row.user_id != user_id:
        raise HTTPException(status_code=404, detail="Atom not found")
    return row


def _embed(row: MemoryAtom):
    from ..provider import get_vector_store

    get_vector_store().upsert(
        str(row.memory_id),
        row.content,
        {
            "memory_type": row.memory_type,
            "subject": row.subject,
            "attribute": row.attribute,
            "priority": row.priority,
            "is_active": row.is_active,
            "user_id": str(row.user_id),
        },
    )


@router.get("/summary", response_model=DashboardSummary)
def summary(db: Session = Depends(get_db), user_id: uuid.UUID = Depends(current_user_id)):
    uid = user_id
    total = db.scalar(
        select(func.count()).select_from(MemoryAtom).where(MemoryAtom.user_id == uid)
    ) or 0
    active = db.scalar(
        select(func.count())
        .select_from(MemoryAtom)
        .where(MemoryAtom.user_id == uid, MemoryAtom.is_active.is_(True))
    ) or 0
    archived = db.scalar(
        select(func.count())
        .select_from(MemoryAtom)
        .where(MemoryAtom.user_id == uid, MemoryAtom.retention_status == "ARCHIVED")
    ) or 0
    sessions = db.scalar(
        select(func.count()).select_from(ChatSession).where(ChatSession.user_id == uid)
    ) or 0
    # Logs are owned through their session / memory, so the counts are scoped
    # by joining instead of counting every user's rows.
    retr = db.scalar(
        select(func.count()).select_from(RetrievalLog)
        .join(ChatSession, RetrievalLog.session_id == ChatSession.session_id)
        .where(ChatSession.user_id == uid)
    ) or 0
    retn = db.scalar(
        select(func.count()).select_from(RetentionLog)
        .join(MemoryAtom, RetentionLog.memory_id == MemoryAtom.memory_id)
        .where(MemoryAtom.user_id == uid)
    ) or 0
    from datetime import datetime, timedelta, timezone

    expiring = db.scalar(
        select(func.count())
        .select_from(MemoryAtom)
        .where(
            MemoryAtom.user_id == uid,
            MemoryAtom.is_active.is_(True),
            MemoryAtom.expires_at.is_not(None),
            MemoryAtom.expires_at <= datetime.now(timezone.utc) + timedelta(days=7),
        )
    ) or 0
    return DashboardSummary(
        active_atoms=active,
        archived_atoms=archived,
        total_atoms=total,
        total_sessions=sessions,
        retrieval_count=retr,
        retention_count=retn,
        expiring_soon=expiring,
    )


@router.get("/atoms", response_model=list[AtomOut])
def list_atoms(
    filter: str = Query("active", pattern="^(active|archived|all|ignored|pinned)$"),
    memory_type: str | None = Query(None),
    priority: str | None = Query(None),
    db: Session = Depends(get_db),
    user_id: uuid.UUID = Depends(current_user_id),
):
    stmt = select(MemoryAtom).where(MemoryAtom.user_id == user_id)
    if filter == "active":
        stmt = stmt.where(MemoryAtom.is_active.is_(True))
    elif filter == "archived":
        stmt = stmt.where(MemoryAtom.retention_status == "ARCHIVED")
    elif filter == "ignored":
        stmt = stmt.where(MemoryAtom.retention_status == "IGNORED")
    elif filter == "pinned":
        stmt = stmt.where(MemoryAtom.is_pinned.is_(True))
    if memory_type:
        stmt = stmt.where(MemoryAtom.memory_type == memory_type.upper())
    if priority:
        stmt = stmt.where(MemoryAtom.priority == priority.upper())
    stmt = stmt.order_by(MemoryAtom.created_at.desc())
    return db.scalars(stmt).all()


@router.post("/atoms", response_model=AtomOut)
def create_atom(body: AtomIn, db: Session = Depends(get_db),
                user_id: uuid.UUID = Depends(current_user_id)):
    """Manually add a memory atom; runs through TemporalManager so versioning
    and the active-uniqueness invariant stay intact."""
    get_or_create_user(db, user_id)
    tm = TemporalManager(db)
    result = tm.process_atoms(
        user_id, session_id=None, source_message_id=None, atoms=[body.model_dump()]
    )[0]
    row = db.get(MemoryAtom, result.memory_id)
    if result.closed_memory_id:
        from ..provider import get_vector_store

        get_vector_store().delete(str(result.closed_memory_id))
    _embed(row)
    db.commit()
    db.refresh(row)
    return row


@router.patch("/atoms/{memory_id}", response_model=AtomOut)
def update_atom(
    memory_id: uuid.UUID, body: AtomUpdate, db: Session = Depends(get_db),
    user_id: uuid.UUID = Depends(current_user_id),
):
    row = _owned_atom(db, memory_id, user_id)
    data = body.model_dump(exclude_unset=True)
    if any(key in data and data[key] != getattr(row, key)
           for key in ("memory_type", "subject", "attribute", "value", "content")):
        row.source_quote = None
    for key, value in data.items():
        setattr(row, key, value)
    # Keep the confirmation flag in sync with the confidence rule (R.2):
    # an atom is "confirmed" iff its confidence is at/above the auto-commit
    # threshold. A manual confidence edit must not leave a stale flag.
    if "confidence_score" in data:
        from ..config import settings

        row.is_confirmed = (
            row.confidence_score >= settings.confidence_auto_commit
        )
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Another active atom already uses this subject/attribute",
        )
    db.commit()
    _embed(row)
    db.refresh(row)
    return row


@router.delete("/atoms/{memory_id}", status_code=204)
def delete_atom(memory_id: uuid.UUID, db: Session = Depends(get_db),
                user_id: uuid.UUID = Depends(current_user_id)):
    row = _owned_atom(db, memory_id, user_id)
    db.delete(row)
    db.commit()
    from ..provider import get_vector_store

    get_vector_store().delete(str(memory_id))


@router.post("/atoms/{memory_id}/restore", response_model=AtomOut)
def restore_atom(memory_id: uuid.UUID, db: Session = Depends(get_db),
                 user_id: uuid.UUID = Depends(current_user_id)):
    """Re-activate an archived or superseded atom and re-embed it."""
    from datetime import datetime, timezone

    row = _owned_atom(db, memory_id, user_id)
    from ..services.retention import restore_eligibility

    refusal = restore_eligibility(row)
    if refusal:
        raise HTTPException(status_code=409, detail=refusal)
    row.is_active = True
    row.retention_status = "ACTIVE"
    row.valid_until = None
    row.archived_at = None
    row.updated_at = datetime.now(timezone.utc)
    row.access_count = (row.access_count or 0) + 1
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="An active atom already exists for this subject/attribute",
        )
    db.add(
        RetentionLog(
            memory_id=row.memory_id,
            action="RESTORE",
            reason="restored to active by user",
            score=1.0,
        )
    )
    db.commit()
    _embed(row)
    db.refresh(row)
    return row


@router.get("/atoms/{memory_id}/versions", response_model=list[FactVersionOut])
def atom_versions(memory_id: uuid.UUID, db: Session = Depends(get_db),
                  user_id: uuid.UUID = Depends(current_user_id)):
    _owned_atom(db, memory_id, user_id)
    return db.scalars(
        select(FactVersion).where(
            FactVersion.user_id == user_id,
            (FactVersion.old_memory_id == memory_id)
            | (FactVersion.new_memory_id == memory_id),
        )
    ).all()


@router.get("/fact-versions", response_model=list[FactVersionOut])
def list_fact_versions(db: Session = Depends(get_db),
                       user_id: uuid.UUID = Depends(current_user_id)):
    return db.scalars(
        select(FactVersion)
        .where(FactVersion.user_id == user_id)
        .order_by(FactVersion.changed_at.desc())
        .limit(200)
    ).all()


@router.get("/retrieval-logs", response_model=list[RetrievalLogOut])
def list_retrieval_logs(
    limit: int = Query(50, ge=1, le=1000), db: Session = Depends(get_db),
    user_id: uuid.UUID = Depends(current_user_id),
):
    return db.scalars(
        select(RetrievalLog)
        .join(ChatSession, RetrievalLog.session_id == ChatSession.session_id)
        .where(ChatSession.user_id == user_id)
        .order_by(RetrievalLog.created_at.desc()).limit(limit)
    ).all()


@router.get("/retention-logs", response_model=list[RetentionLogOut])
def list_retention_logs(db: Session = Depends(get_db),
                        user_id: uuid.UUID = Depends(current_user_id)):
    return db.scalars(
        select(RetentionLog)
        .join(MemoryAtom, RetentionLog.memory_id == MemoryAtom.memory_id)
        .where(MemoryAtom.user_id == user_id)
        .order_by(RetentionLog.created_at.desc()).limit(200)
    ).all()


@router.post("/retention/sweep", response_model=RetentionSweepResult)
def retention_sweep(body: RetentionSweepRequest, db: Session = Depends(get_db),
                    user_id: uuid.UUID = Depends(current_user_id)):
    from ..config import settings
    from ..provider import get_vector_store

    mgr = RetentionManager(
        db,
        event_threshold_days=settings.retention_event_threshold_days,
        score_threshold=settings.retention_score_threshold,
        stale_unused_days=settings.retention_stale_unused_days,
        purge_grace_days=settings.retention_purge_grace_days,
    )
    archived, logs = mgr.run_sweep(dry_run=body.dry_run, user_id=user_id)
    purged_ids = purge_expired_archives(
        db, grace_days=settings.retention_purge_grace_days, dry_run=body.dry_run,
        user_id=user_id,
    )
    if not body.dry_run:
        vs = get_vector_store()
        for a in archived:
            vs.delete(str(a.memory_id))
        for pid in purged_ids:
            vs.delete(str(pid))
    db.commit()
    return RetentionSweepResult(
        archived=[AtomOut.model_validate(a) for a in archived],
        logged=[RetentionLogOut.model_validate(l) for l in logs],
        purged_count=len(purged_ids),
    )