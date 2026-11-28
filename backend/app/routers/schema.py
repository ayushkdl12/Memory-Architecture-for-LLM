from fastapi import APIRouter, Depends
from sqlalchemy import inspect
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Base

router = APIRouter(prefix="/api/schema", tags=["schema"])


@router.get("")
def database_schema(db: Session = Depends(get_db)):
    inspector = inspect(db.connection())
    tables = []
    for name in sorted(set(inspector.get_table_names()) & set(Base.metadata.tables)):
        primary = inspector.get_pk_constraint(name)["constrained_columns"]
        foreign = {}
        for key in inspector.get_foreign_keys(name):
            for column, target in zip(key["constrained_columns"], key["referred_columns"]):
                foreign[column] = f'{key["referred_table"]}.{target}'
        tables.append({
            "name": name,
            "columns": [
                dict(name=c["name"], type=str(c["type"]), primary=c["name"] in primary,
                     references=foreign.get(c["name"]), nullable=c["nullable"])
                for c in inspector.get_columns(name)
            ],
        })
    return tables
