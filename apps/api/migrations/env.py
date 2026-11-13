"""Migrations use the same private connection settings as the application."""

import psycopg
from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from civiscope_api.settings import get_settings

settings = get_settings()
engine = create_engine(
    "postgresql+psycopg://",
    creator=lambda: psycopg.connect(
        str(settings.database_url), connect_timeout=settings.db_connect_timeout_seconds
    ),
    poolclass=NullPool,
    hide_parameters=True,
)
with engine.connect() as connection:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()
