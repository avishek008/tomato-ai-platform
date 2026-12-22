import pytest

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    create_async_engine,
)

from sqlalchemy.pool import NullPool

from backend.control_plane.router import router as eval_router
from backend.shared.config import get_settings
from backend.shared.database import get_db


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def db_connection():

    settings = get_settings()

    test_engine = create_async_engine(
        settings.database_url,
        poolclass=NullPool,
        echo=False,
        hide_parameters=True,
    )

    try:
        async with test_engine.connect() as connection:

            transaction = await connection.begin()

            try:
                yield connection

            finally:
                if transaction.is_active:
                    await transaction.rollback()

    finally:
        await test_engine.dispose()


@pytest.fixture
async def eval_client(db_connection):

    test_app = FastAPI()

    test_app.include_router(eval_router)

    async def override_get_db():

        async with AsyncSession(
            bind=db_connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as session:

            yield session

    test_app.dependency_overrides[get_db] = override_get_db

    transport = ASGITransport(app=test_app)

    async with AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:

        yield client