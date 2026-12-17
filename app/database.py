from collections.abc import AsyncGenerator

from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.config import get_settings


class Base(DeclarativeBase):
    pass


def build_engine(database_url: str | None = None) -> AsyncEngine:
    settings = get_settings()
    url = database_url or settings.async_database_url
    connect_args = {}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False

    eng = create_async_engine(
        url,
        echo=False,
        future=True,
        connect_args=connect_args,
    )

    if url.startswith("sqlite"):

        @event.listens_for(eng.sync_engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return eng


engine = build_engine()
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session


async def seed_default_groups(session: AsyncSession) -> None:
    from app.models.chat import ChatGroup

    result = await session.execute(
        select(ChatGroup).where(ChatGroup.group_name == "public-chat")
    )
    if result.scalar_one_or_none() is None:
        session.add(ChatGroup(group_name="public-chat", is_private=False))
        await session.commit()


async def init_db(target_engine: AsyncEngine | None = None) -> None:
    # Ensure all models are imported before creating tables
    import app.models  # noqa: F401

    eng = target_engine or engine
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = (
        AsyncSessionLocal
        if target_engine is None
        else async_sessionmaker(bind=eng, class_=AsyncSession, expire_on_commit=False)
    )
    async with session_factory() as session:
        await seed_default_groups(session)
