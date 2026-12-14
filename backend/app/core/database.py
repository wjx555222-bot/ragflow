from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import DeclarativeBase
from app.core.config import settings

engine = create_async_engine(settings.database_url, echo=False)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncSession:
    async with async_session() as session:
        try:
            yield session
        finally:
            await session.close()


async def init_db():
    from app.core.connection_migration import backup_connection_protocol, migrate_connection_protocol
    backup_connection_protocol(engine)
    from app.core.model_connections import ModelConnection, ModelSelection
    import app.models
    from app.core.migrations import backup_before_storage_migration, migrate_storage_key
    backup_before_storage_migration(engine)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(migrate_connection_protocol)
        await conn.run_sync(migrate_storage_key)
    from app.services.identifier_index import backfill_identifier_index
    await backfill_identifier_index()
    from app.services.keyword_index import backfill_keyword_index
    await backfill_keyword_index()
