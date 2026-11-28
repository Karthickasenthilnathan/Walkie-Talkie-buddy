"""Declarative base + shared column helpers for the `rag` schema."""
import uuid
from datetime import datetime
from typing import Annotated

from sqlalchemy import MetaData, Uuid, text
from sqlalchemy.dialects.postgresql import TIMESTAMP
from sqlalchemy.orm import DeclarativeBase, mapped_column

RAG_SCHEMA = "rag"

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",     #every index
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",        #unique constraint
    "ck": "ck_%(table_name)s_%(constraint_name)s", #check constraint
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",   #foreign key
    "pk": "pk_%(table_name)s",   #primary key
}


class Base(DeclarativeBase):
    metadata = MetaData(schema=RAG_SCHEMA, naming_convention=NAMING_CONVENTION)


# Reusable annotated columns
UUIDPk = Annotated[
    uuid.UUID,
    mapped_column(Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")),
]
CreatedAt = Annotated[
    datetime,
    mapped_column(TIMESTAMP(timezone=True), server_default=text("now()")),
]
TZ = TIMESTAMP(timezone=True)


def in_list(col: str, values: tuple[str, ...]) -> str:
    """SQL text for CHECK (col IN (...))."""
    return f"{col} IN (" + ",".join(f"'{v}'" for v in values) + ")"
