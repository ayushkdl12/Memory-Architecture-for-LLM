from collections.abc import Generator

from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session, sessionmaker

from .config import settings
from . import models  # noqa: F401  (register models with Base.metadata)

engine = create_engine(settings.database_url, pool_pre_ping=True)

# Make sure the schema/objects exist. checkfirst=True skips anything already
# created by db/schema.sql, so this also works on a fresh database.
with engine.begin() as connection:
    models.Base.metadata.create_all(bind=connection, checkfirst=True)
    if not any(c["name"] == "source_quote" for c in inspect(connection).get_columns("memory_atoms")):
        connection.exec_driver_sql("ALTER TABLE memory_atoms ADD COLUMN IF NOT EXISTS source_quote TEXT")
    # Older audit entries have unknown prompt membership. Preserve that as NULL.
    columns = inspect(connection).get_columns("retrieval_logs")
    if not any(c["name"] == "injected_memory_ids" for c in columns):
        connection.exec_driver_sql("ALTER TABLE retrieval_logs ADD COLUMN IF NOT EXISTS injected_memory_ids JSONB")

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()