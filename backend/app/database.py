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
    # Keep the deployed partial index aligned with the versioning policy.  SQLAlchemy
    # create_all() does not alter an existing index, so databases created before RULE
    # became versioned would otherwise allow duplicate active RULE rows.
    if connection.dialect.name == "postgresql":
        index_def = connection.exec_driver_sql(
            "SELECT indexdef FROM pg_indexes "
            "WHERE schemaname = current_schema() "
            "AND indexname = 'uq_memory_active_subject_attribute'"
        ).scalar()
        if index_def and "'RULE'" not in index_def:
            connection.exec_driver_sql("DROP INDEX uq_memory_active_subject_attribute")
            connection.exec_driver_sql("""
                CREATE UNIQUE INDEX uq_memory_active_subject_attribute
                    ON memory_atoms (user_id, subject, attribute)
                    WHERE is_active = TRUE
                      AND memory_type IN ('FACT','PREFERENCE','GOAL','RULE')
            """)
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