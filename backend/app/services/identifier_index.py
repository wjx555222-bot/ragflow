"""Whole-corpus identifier lookup scoped to committed, ready knowledge-base chunks."""

from sqlalchemy import select, insert, delete, exists, func

from app.models.document import Document
from app.models.document_chunk import DocumentChunk, ChunkIdentifier
from app.services.identifier_match import identifier_tokens


async def index_chunk_identifiers(db, chunks: list[tuple[str, str]], *, index_keywords=True) -> None:
    """Participates in the caller's SQL transaction, never commits partial ingestion."""
    for start in range(0, len(chunks), 200):
        records = []
        for chunk_id, content in chunks[start:start + 200]:
            records.append({'chunk_id': chunk_id, 'identifier': ''})
            records.extend({'chunk_id': chunk_id, 'identifier': value}
                           for value in identifier_tokens(content, limit=None))
        if records:
            await db.execute(insert(ChunkIdentifier), records)
    if index_keywords:
        from app.services.keyword_index import index_chunk_keywords
        await index_chunk_keywords(db, chunks)


async def delete_chunk_identifiers(db, chunk_ids) -> None:
    await db.execute(delete(ChunkIdentifier).where(ChunkIdentifier.chunk_id.in_(chunk_ids)))
    from app.services.keyword_index import delete_chunk_keywords
    await delete_chunk_keywords(db, chunk_ids)


async def backfill_identifier_index() -> None:
    from app.core.database import async_session
    # SQL bulk deletes on older versions could leave terms after their source is removed.
    async with async_session() as db:
        await db.execute(delete(ChunkIdentifier).where(~exists(select(DocumentChunk.id).where(
            DocumentChunk.id == ChunkIdentifier.chunk_id))))
        await db.commit()
    last_id = None
    while True:
        async with async_session() as db:
            query = select(DocumentChunk.id, DocumentChunk.content).where(
                ~exists(select(ChunkIdentifier.chunk_id).where(
                    ChunkIdentifier.chunk_id == DocumentChunk.id, ChunkIdentifier.identifier == ''))
            )
            if last_id is not None:
                query = query.where(DocumentChunk.id > last_id)
            rows = (await db.execute(query.order_by(DocumentChunk.id).limit(200))).all()
            if not rows:
                return
            await index_chunk_identifiers(db, [(row.id, row.content) for row in rows], index_keywords=False)
            await db.commit()
            last_id = rows[-1].id


async def identifier_candidates(kb_id: str, identifiers: list[str], limit: int = 50) -> list[str]:
    if not identifiers:
        return []
    from app.core.database import async_session
    async with async_session() as db:
        rows = await db.scalars(select(ChunkIdentifier.chunk_id).join(DocumentChunk,
            DocumentChunk.id == ChunkIdentifier.chunk_id).join(Document,
            Document.id == DocumentChunk.document_id).where(
            Document.knowledge_base_id == kb_id, Document.status == 'ready',
            ChunkIdentifier.identifier.in_(identifiers)).group_by(ChunkIdentifier.chunk_id)
            .order_by(func.count().desc(), ChunkIdentifier.chunk_id).limit(limit))
        return list(rows.all())
