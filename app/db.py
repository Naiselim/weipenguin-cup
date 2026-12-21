"""Database connections for local SQLite and hosted PostgreSQL."""

from __future__ import annotations

import os
from functools import lru_cache

from sqlalchemy import URL, create_engine, event, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.pool import NullPool

from app import config


@lru_cache
def engine() -> Engine:
    url = os.getenv("DATABASE_URL", "").strip()
    if url:
        address = make_url(url)
        if address.get_backend_name() not in ("postgres", "postgresql"):
            raise ValueError("DATABASE_URL must be a PostgreSQL URL")
        return create_engine(
            address.set(drivername="postgresql+psycopg"),
            poolclass=NullPool,
            connect_args={"connect_timeout": 10, "prepare_threshold": None},
        )
    if os.getenv("VERCEL"):
        raise RuntimeError("Set DATABASE_URL to a Neon connection string on Vercel")
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    local = create_engine(
        URL.create("sqlite", database=str(config.DB_PATH)),
        connect_args={"check_same_thread": False, "timeout": 10},
    )

    @event.listens_for(local, "connect")
    def enable_foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys = ON")

    return local


def init_db() -> str:
    from app.schema import schema, season
    from app.services.common import fresh_season

    target = engine()
    with target.begin() as conn:
        if target.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(538821)"))
        else:
            conn.exec_driver_sql("PRAGMA journal_mode=WAL")
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        schema.create_all(conn)
        if not conn.scalar(season.select().with_only_columns(season.c.id)):
            conn.execute(
                season.insert().values(
                    id=1,
                    state=fresh_season(config.cfg("tournament", "periods", default=4)),
                )
            )
        seed_titles(conn)
    return "PostgreSQL" if target.dialect.name == "postgresql" else str(config.DB_PATH)


def seed_titles(conn):
    from app.schema import titles
    from app.services.scoring import TITLES

    existing = set(conn.scalars(titles.select().with_only_columns(titles.c.code)))
    for code, (name, points) in TITLES.items():
        if code not in existing:
            conn.execute(titles.insert().values(code=code, name=name, points=points))
