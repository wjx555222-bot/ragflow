"""Bounded keyword recall and rank fusion, without another model request.

Chinese bigrams support unsegmented text. This is lexical overlap, not BM25.
"""
import re
from sqlalchemy import select, insert, delete, exists, func
from app.models.document import Document
from app.models.document_chunk import DocumentChunk, ChunkKeyword


def keyword_terms(text: str) -> list[str]:
    terms = set()
    for word in re.findall(r'[A-Za-z0-9_]+|[\u4e00-\u9fff]+', text.casefold()):
        if '\u4e00' <= word[0] <= '\u9fff':
            terms.update(word[i:i + 2] for i in range(len(word) - 1))
        elif 2 <= len(word) <= 64:
            terms.add(word)
    return sorted(terms)


async def index_chunk_keywords(db, chunks):
    for start in range(0, len(chunks), 100):
        records = [{'chunk_id': id, 'term': term}
                   for id, text in chunks[start:start + 100]
                   for term in ['', *keyword_terms(text)]]
        if records:
            await db.execute(insert(ChunkKeyword), records)


async def delete_chunk_keywords(db, chunk_ids):
    await db.execute(delete(ChunkKeyword).where(ChunkKeyword.chunk_id.in_(chunk_ids)))


async def backfill_keyword_index():
    from app.core.database import async_session
    async with async_session() as db:
        await db.execute(delete(ChunkKeyword).where(~exists(select(DocumentChunk.id).where(
            DocumentChunk.id == ChunkKeyword.chunk_id))))
        await db.commit()
    cursor = None
    while True:
        async with async_session() as db:
            query = select(DocumentChunk.id, DocumentChunk.content).where(~exists(
                select(ChunkKeyword.chunk_id).where(ChunkKeyword.chunk_id == DocumentChunk.id,
                                                   ChunkKeyword.term == '')))
            if cursor is not None:
                query = query.where(DocumentChunk.id > cursor)
            rows = (await db.execute(query.order_by(DocumentChunk.id).limit(100))).all()
            if not rows:
                return
            await index_chunk_keywords(db, [(row.id, row.content) for row in rows])
            await db.commit()
            cursor = rows[-1].id


async def keyword_candidates(kb_id: str, query: str, limit=50) -> list[str]:
    from app.core.database import async_session
    # Bound SQL parameters even for a long natural language question.
    terms = keyword_terms(query)[:64]
    if not terms:
        return []
    async with async_session() as db:
        rows = await db.scalars(select(ChunkKeyword.chunk_id).join(DocumentChunk,
            DocumentChunk.id == ChunkKeyword.chunk_id).join(Document).where(
            Document.knowledge_base_id == kb_id, Document.status == 'ready',
            ChunkKeyword.term.in_(terms)).group_by(ChunkKeyword.chunk_id).order_by(
                func.count().desc(), ChunkKeyword.chunk_id).limit(min(50, max(1, limit))))
        return list(rows.all())


def fused_ranks(semantic_ids: list[str], lexical_ids: list[str]) -> dict[str, float]:
    scores = {}
    for ranking in (semantic_ids, lexical_ids):
        for position, id in enumerate(dict.fromkeys(ranking), 1):
            scores[id] = scores.get(id, 0) + 1 / (60 + position)
    return scores
