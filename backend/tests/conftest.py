from __future__ import annotations

from collections.abc import Generator

import pytest
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.models import (
    Base,
    ChatSession,
    FactVersion,
    MemoryAtom,
    Message,
    RetrievalLog,
    RetentionLog,
    SearchLog,
    UserSettings,
)

engine = create_engine(settings.database_url, pool_pre_ping=True)
Base.metadata.create_all(bind=engine, checkfirst=True)


def snapshot_ids(db: Session) -> dict:
    """IDs of every row that exists BEFORE a test runs.

    The demo DB is shared with the live server (LoCoMo + Aarav seed data), so
    tests must never wipe it. This snapshot lets cleanup delete only the rows
    a test itself created.
    """
    return {
        "sessions": set(db.scalars(select(ChatSession.session_id)).all()),
        "messages": set(db.scalars(select(Message.message_id)).all()),
        "atoms": set(db.scalars(select(MemoryAtom.memory_id)).all()),
        "fact_versions": set(db.scalars(select(FactVersion.version_id)).all()),
        "search_logs": set(db.scalars(select(SearchLog.search_id)).all()),
        "retrieval_logs": set(db.scalars(select(RetrievalLog.retrieval_id)).all()),
        "retention_logs": set(db.scalars(select(RetentionLog.retention_id)).all()),
        "settings": set(db.scalars(select(UserSettings.user_id)).all()),
    }


def delete_rows_not_in(before: dict) -> None:
    """Delete only rows created during the test (everything not in the
    pre-test snapshot), preserving seeded demo data."""
    db = SessionLocal()
    try:
        if before["retention_logs"]:
            db.execute(delete(RetentionLog).where(RetentionLog.retention_id.not_in(before["retention_logs"])))
        else:
            db.execute(delete(RetentionLog))

        if before["search_logs"]:
            db.execute(delete(SearchLog).where(SearchLog.search_id.not_in(before["search_logs"])))
        else:
            db.execute(delete(SearchLog))

        if before["retrieval_logs"]:
            db.execute(delete(RetrievalLog).where(RetrievalLog.retrieval_id.not_in(before["retrieval_logs"])))
        else:
            db.execute(delete(RetrievalLog))

        if before["fact_versions"]:
            db.execute(delete(FactVersion).where(FactVersion.version_id.not_in(before["fact_versions"])))
        else:
            db.execute(delete(FactVersion))

        if before["atoms"]:
            db.execute(delete(MemoryAtom).where(MemoryAtom.memory_id.not_in(before["atoms"])))
        else:
            db.execute(delete(MemoryAtom))

        if before["messages"]:
            db.execute(delete(Message).where(Message.message_id.not_in(before["messages"])))
        else:
            db.execute(delete(Message))

        if before["sessions"]:
            db.execute(delete(ChatSession).where(ChatSession.session_id.not_in(before["sessions"])))
        else:
            db.execute(delete(ChatSession))

        if before["settings"]:
            db.execute(delete(UserSettings).where(UserSettings.user_id.not_in(before["settings"])))
        else:
            db.execute(delete(UserSettings))
        db.commit()
    finally:
        db.close()


@pytest.fixture
def db() -> Generator[Session, None, None]:
    """Transactional test session — every test rolls back its changes."""
    conn = engine.connect()
    trans = conn.begin()
    session = Session(bind=conn)
    try:
        yield session
    finally:
        session.close()
        conn.close()
