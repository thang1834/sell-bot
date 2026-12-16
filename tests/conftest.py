import base64

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from sell_bot.db import models  # noqa: F401
from sell_bot.db.base import Base

MASTER_KEY = base64.b64encode(b"k" * 32).decode()


@pytest.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()
