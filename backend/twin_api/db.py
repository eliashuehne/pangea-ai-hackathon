import os

from sqlalchemy import Column, MetaData, Table, Text, create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

metadata = MetaData()
projects = Table(
    "projects",
    metadata,
    Column("id", Text, primary_key=True),
    Column("name", Text, nullable=False),
    Column("boundary_ref", Text, nullable=False),
)


def database_url() -> URL | None:
    value = os.environ.get("DATABASE_URL")
    if not value:
        return None

    try:
        url = make_url(value)
    except (ArgumentError, ValueError):
        raise RuntimeError("DATABASE_URL must be a PostgreSQL URL") from None
    if url.drivername not in {"postgres", "postgresql", "postgresql+psycopg"}:
        raise RuntimeError("DATABASE_URL must be a PostgreSQL URL")
    return url.set(drivername="postgresql+psycopg")


def require_database_url() -> URL:
    url = database_url()
    if url is None:
        raise RuntimeError("DATABASE_URL is required")
    return url


def create_database_engine(url: URL, **kwargs):
    return create_engine(
        url,
        connect_args={"connect_timeout": 2},
        hide_parameters=True,
        pool_pre_ping=True,
        **kwargs,
    )
