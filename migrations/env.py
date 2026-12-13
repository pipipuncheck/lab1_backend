"""Alembic env: DSN из LAB3_DATABASE_URL, метаданные из lab3/lab4 persistence."""

from __future__ import annotations

import os

from alembic import context
from sqlalchemy import create_engine

from lab3.persistence import Base
import lab4.persistence  # noqa: F401  (регистрирует таблицы ЛР 4 в metadata)

config = context.config
DEFAULT_DSN = "postgresql+psycopg://lab3:lab3@127.0.0.1:55432/lab3"
dsn = os.getenv("LAB3_DATABASE_URL", DEFAULT_DSN).replace("%", "%%")
config.set_main_option("sqlalchemy.url", dsn)
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(config.get_main_option("sqlalchemy.url"))
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
