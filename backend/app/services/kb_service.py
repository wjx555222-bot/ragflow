from app.core.index_lock import index_locked
import asyncio
import json
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, update, delete
from app.models.knowledge_base import KnowledgeBase
from app.models.document import Document
from app.models.document_chunk import DocumentChunk
from app.services.document_service import create_embeddings
from app.services.vector_store import add_chunks, delete_collection, get_chroma_collection, replace_collection, delete_chunk_ids
from app.core.logging import get_logger

logger = get_logger(__name__)


def _copied_metadata(raw: str | None, document: Document, chunk_index: int) -> dict:
    """Keep verifiable page/row locations while rebinding a copied chunk."""
    try:
        original = json.loads(raw or "{}")
    except (TypeError, ValueError):
        original = {}
    if not isinstance(original, dict):
        original = {}
    location = {}
    page = original.get("page_number")
    if isinstance(page, int) and page > 0:
        location["page_number"] = page
    sheet = original.get("sheet_name")
    start = original.get("row_start")
    end = original.get("row_end")
    if isinstance(sheet, str) and sheet and isinstance(start, int) and start > 0 and isinstance(end, int) and end >= start:
        location.update(sheet_name=sheet, row_start=start, row_end=end)
    return {"document_id": document.id, "filename": document.filename,
            "knowledge_base_id": document.knowledge_base_id,
            "chunk_index": chunk_index, **location}


@index_locked("source_id")
async def copy_knowledge_base(db: AsyncSession, source_id: str, user_id: str, new_name: str | None = None) -> KnowledgeBase:
    src_result = await db.execute(select(KnowledgeBase).where(KnowledgeBase.id == source_id, KnowledgeBase.user_id == user_id))
    src = src_result.scalar_one_or_none()
    if not src:
        raise HTTPException(status_code=404, detail="Source knowledge base not found")

    new_kb = KnowledgeBase(
        name=new_name or f"{src.name} (Copy)",
        description=src.description,
        user_id=user_id,
    )
    db.add(new_kb)
    await db.flush()

    docs_result = await db.execute(
        select(Document).where(Document.knowledge_base_id == source_id, Document.status == "ready")
    )
    documents = docs_result.scalars().all()

    added_ids = []
    destination_id = new_kb.id
    for doc in documents:
        new_doc = Document(
            knowledge_base_id=new_kb.id,
            filename=doc.filename,
            storage_key=doc.storage_key,
            file_type=doc.file_type,
            file_size=doc.file_size,
            status="ready",
            chunks_count=doc.chunks_count,
        )
        db.add(new_doc)
        await db.flush()
        from app.models.document import DocumentExtractionAudit
        if doc.extraction_audit is not None:
            db.add(DocumentExtractionAudit(document_id=new_doc.id,warnings=doc.extraction_audit.warnings))

        chunks_result = await db.execute(
            select(DocumentChunk).where(DocumentChunk.document_id == doc.id).order_by(DocumentChunk.chunk_index)
        )
        chunks = chunks_result.scalars().all()

        if chunks:
            new_chunks = []
            chunk_ids = []
            texts = []
            metadatas = []
            for c in chunks:
                nc = DocumentChunk(
                    document_id=new_doc.id,
                    chunk_index=c.chunk_index,
                    content=c.content,
                    chunk_metadata=c.chunk_metadata,
                )
                new_chunks.append(nc)

            db.add_all(new_chunks)
            await db.flush()

            for nc, source_chunk in zip(new_chunks, chunks):
                metadata = _copied_metadata(source_chunk.chunk_metadata, new_doc, nc.chunk_index)
                nc.chunk_metadata = json.dumps(metadata, ensure_ascii=False)
                chunk_ids.append(nc.id)
                texts.append(nc.content)
                metadatas.append(metadata)

            try:
                from app.services.identifier_index import index_chunk_identifiers
                await index_chunk_identifiers(db, list(zip(chunk_ids, texts)))
                added_ids.extend(chunk_ids)
                embeddings = await create_embeddings(texts)
                await asyncio.to_thread(add_chunks, kb_id=new_kb.id, chunk_ids=chunk_ids,
                                        texts=texts, embeddings=embeddings, metadatas=metadatas)
            except Exception as e:
                await db.rollback()
                try:
                    await asyncio.to_thread(delete_chunk_ids, destination_id, added_ids)
                except Exception:
                    logger.exception("Copy vector cleanup failed")
                raise HTTPException(503, "Copy failed while indexing; no database changes committed") from e

    await db.commit()
    await db.refresh(new_kb)
    return new_kb


@index_locked("source_ids", "target_id")
async def merge_knowledge_bases(db: AsyncSession, source_ids: list[str], target_id: str, user_id: str) -> KnowledgeBase:
    target_result = await db.execute(
        select(KnowledgeBase).where(KnowledgeBase.id == target_id, KnowledgeBase.user_id == user_id)
    )
    target = target_result.scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Target knowledge base not found")

    # Authorize every source before any writes or vector side effects.
    source_ids = list(dict.fromkeys(source_ids))
    for source_id in source_ids:
        source = await db.scalar(select(KnowledgeBase).where(
            KnowledgeBase.id == source_id, KnowledgeBase.user_id == user_id))
        if source is None:
            raise HTTPException(status_code=404, detail="Source knowledge base not found")

    added_ids = []
    for src_id in source_ids:
        if src_id == target_id:
            continue
        docs_result = await db.execute(
            select(Document).where(Document.knowledge_base_id == src_id, Document.status == "ready")
        )
        documents = docs_result.scalars().all()

        for doc in documents:
            chunks_result = await db.execute(
                select(DocumentChunk).where(DocumentChunk.document_id == doc.id).order_by(DocumentChunk.chunk_index)
            )
            chunks = chunks_result.scalars().all()

            if not chunks:
                continue

            new_doc = Document(
                knowledge_base_id=target_id,
                filename=f"[merged] {doc.filename}",
                storage_key=doc.storage_key,
                file_type=doc.file_type,
                file_size=doc.file_size,
                status="ready",
                chunks_count=len(chunks),
            )
            db.add(new_doc)
            await db.flush()
            from app.models.document import DocumentExtractionAudit
            if doc.extraction_audit is not None:
                db.add(DocumentExtractionAudit(document_id=new_doc.id,warnings=doc.extraction_audit.warnings))

            new_chunks = []
            chunk_ids = []
            texts = []
            metadatas = []
            for c in chunks:
                nc = DocumentChunk(document_id=new_doc.id, chunk_index=c.chunk_index, content=c.content, chunk_metadata=c.chunk_metadata)
                new_chunks.append(nc)
            db.add_all(new_chunks)
            await db.flush()

            for nc, source_chunk in zip(new_chunks, chunks):
                metadata = _copied_metadata(source_chunk.chunk_metadata, new_doc, nc.chunk_index)
                nc.chunk_metadata = json.dumps(metadata, ensure_ascii=False)
                chunk_ids.append(nc.id)
                texts.append(nc.content)
                metadatas.append(metadata)

            try:
                from app.services.identifier_index import index_chunk_identifiers
                await index_chunk_identifiers(db, list(zip(chunk_ids, texts)))
                added_ids.extend(chunk_ids)
                embeddings = await create_embeddings(texts)
                await asyncio.to_thread(add_chunks, kb_id=target_id, chunk_ids=chunk_ids,
                                        texts=texts, embeddings=embeddings, metadatas=metadatas)
            except Exception as e:
                await db.rollback()
                try:
                    await asyncio.to_thread(delete_chunk_ids, target_id, added_ids)
                except Exception:
                    logger.exception("Merge vector cleanup failed")
                raise HTTPException(503, "Merge failed while indexing; no database changes committed") from e

    await db.commit()
    await db.refresh(target)
    return target


@index_locked("kb_id")
async def rebuild_vector_index(db: AsyncSession, kb_id: str, user_id: str) -> int:
    kb_result = await db.execute(
        select(KnowledgeBase).where(KnowledgeBase.id == kb_id, KnowledgeBase.user_id == user_id)
    )
    if not kb_result.scalar_one_or_none():
        raise ValueError("Knowledge base not found")

    rows = (await db.execute(select(DocumentChunk, Document).join(Document,
        DocumentChunk.document_id == Document.id).where(Document.knowledge_base_id == kb_id)
        .order_by(Document.id, DocumentChunk.chunk_index))).all()
    ids = [chunk.id for chunk, doc in rows]
    texts = [chunk.content for chunk, doc in rows]
    metadata = [{"document_id": doc.id, "filename": doc.filename, "chunk_index": chunk.chunk_index} for chunk, doc in rows]
    embeddings = await create_embeddings(texts)
    await asyncio.to_thread(replace_collection, kb_id, ids, texts, embeddings, metadata)
    return len(ids)


async def get_chunk_preview(db: AsyncSession, kb_id: str, offset: int = 0, limit: int = 20, document_id: str | None = None) -> dict:
    docs_result = await db.execute(
        select(Document).where(Document.knowledge_base_id == kb_id, Document.status == "ready")
        .where(Document.id == document_id if document_id else True)
    )
    documents = docs_result.scalars().all()
    doc_ids = [d.id for d in documents]

    if not doc_ids:
        return {"chunks": [], "total": 0}

    total = await db.scalar(
        select(func.count(DocumentChunk.id)).where(DocumentChunk.document_id.in_(doc_ids))
    )

    chunks_result = await db.execute(
        select(DocumentChunk)
        .where(DocumentChunk.document_id.in_(doc_ids))
        .order_by(DocumentChunk.created_at)
        .offset(offset)
        .limit(limit)
    )
    chunks = chunks_result.scalars().all()

    doc_name_map = {d.id: d.filename for d in documents}
    chunk_list = []
    for c in chunks:
        chunk_list.append({
            "chunk_id": c.id,
            "document_name": doc_name_map.get(c.document_id, "unknown"),
            "chunk_index": c.chunk_index,
            "content": c.content[:400],
            "full_length": len(c.content),
            "created_at": c.created_at.isoformat() if c.created_at else None,
        })

    return {"chunks": chunk_list, "total": total or 0}
