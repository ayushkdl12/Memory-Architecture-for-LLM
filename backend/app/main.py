from __future__ import annotations

from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .database import SessionLocal
from .provider import get_llm_name, get_vector_store
from .routers import chat, documents, memory, schema, sessions
from .routers import settings as settings_router

logger = logging.getLogger(__name__)


def run_boot_retention() -> None:
    """Apply retention policy once on startup so the dashboard reflects the
    current state of every session (expired, low-score, and idle-archived)
    without waiting for the next chat turn."""
    from .services.retention import (
        archive_idle_sessions,
        auto_archive,
        expire_due_atoms,
        restore_legacy_idle_facts,
    )

    try:
        with SessionLocal() as db:
            for atom in restore_legacy_idle_facts(db):
                get_vector_store().upsert(str(atom.memory_id), atom.content, {
                    "memory_type": atom.memory_type, "subject": atom.subject,
                    "attribute": atom.attribute, "priority": atom.priority,
                    "is_active": True, "user_id": str(atom.user_id),
                })
            expired = expire_due_atoms(db)
            archived = auto_archive(db)
            idle_archived = archive_idle_sessions(db)
            db.commit()
        vs = get_vector_store()
        for gone in [*expired, *archived, *idle_archived]:
            vs.delete(str(gone.memory_id))
        if expired or archived or idle_archived:
            logger.info(
                "boot retention: %d expired, %d auto-archived, %d idle-archived",
                len(expired), len(archived), len(idle_archived),
            )
    except Exception as exc:  # retention must never block startup
        logger.warning("boot retention failed (non-fatal): %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    run_boot_retention()
    yield


app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(sessions.router)
app.include_router(chat.router)
app.include_router(documents.router)
app.include_router(schema.router)
app.include_router(memory.router)
app.include_router(settings_router.router)


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "app": settings.app_name,
        "llm_provider": settings.llm_provider,
        "model": get_llm_name(),
    }
