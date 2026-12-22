import asyncio
import os

from getpass import getpass
from logging.config import fileConfig

from alembic import context

from sqlalchemy import URL, pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from backend.shared.config import get_settings
from backend.shared.models import Base


# Load Alembic configuration
config = context.config


# Configure logging
if config.config_file_name is not None:
    fileConfig(config.config_file_name)


# Load application settings
settings = get_settings()


# Register SQLAlchemy metadata
target_metadata = Base.metadata


def get_migration_url() -> URL:

    password = os.getenv("MIGRATION_DB_PASSWORD")

    if not password:
        password = getpass("Enter tomato_owner password: ")

    return URL.create(
        drivername="postgresql+asyncpg",
        username="tomato_owner",
        password=password,
        host=settings.db_host,
        port=settings.db_port,
        database=settings.db_name,
    )


def run_migrations_offline() -> None:

    context.configure(
        dialect_name="postgresql",
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:

    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:

    engine = create_async_engine(
        get_migration_url(),
        poolclass=pool.NullPool,
    )

    try:
        async with engine.connect() as connection:
            await connection.run_sync(do_run_migrations)

    finally:
        await engine.dispose()


def run_migrations_online() -> None:

    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()