from app.core.index_lock import index_locked
import asyncio
from app.core.storage import remove_stored_file
from fastapi import Query, APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from app.core.database import get_db
from app.core.auth import get_current_user
from app.models.user import User
from app.models.knowledge_base import KnowledgeBase
from app.models.document import Document
from app.models.conversation import Conversation
from app.models.document_chunk import DocumentChunk
from app.schemas.knowledge_base import (
    KBCreate, KBUpdate, KBResponse, KBListResponse, KBStatsResponse,
    KBCloneRequest, KBMergeRequest, ChunkPreviewResponse, SearchPreviewRequest, IndexHealthResponse,
)
from app.services.vector_store import delete_collection
from app.core.logging import get_logger
from app.services.kb_service import (
    copy_knowledge_base, merge_knowledge_bases,
    rebuild_vector_index, get_chunk_preview,
)

router = APIRouter(tags=["knowledge_bases"])
logger = get_logger(__name__)


@router.get("", response_model=KBListResponse)
async def list_knowledge_bases(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(KnowledgeBase)
        .where(KnowledgeBase.user_id == current_user.id)
        .order_by(KnowledgeBase.updated_at.desc())
    )
    items = result.scalars().all()
    return KBListResponse(
        total=len(items),
        items=[KBResponse.model_validate(item) for item in items],
    )


@router.post("", response_model=KBResponse, status_code=status.HTTP_201_CREATED)
async def create_knowledge_base(
    data: KBCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    kb = KnowledgeBase(
        user_id=current_user.id,
        name=data.name,
        description=data.description,
    )
    db.add(kb)
    await db.commit()
    await db.refresh(kb)
    return KBResponse.model_validate(kb)


@router.get("/{kb_id}", response_model=KBResponse)
async def get_knowledge_base(
    kb_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(KnowledgeBase).where(
            KnowledgeBase.id == kb_id,
            KnowledgeBase.user_id == current_user.id,
        )
    )
    kb = result.scalar_one_or_none()
    if not kb:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge base not found")
    return KBResponse.model_validate(kb)


@router.get('/{kb_id}/index-health', response_model=IndexHealthResponse)
async def knowledge_index_health(kb_id: str, db: AsyncSession = Depends(get_db),
                                  current_user: User = Depends(get_current_user)):
    owned = await db.scalar(select(KnowledgeBase.id).where(
        KnowledgeBase.id == kb_id, KnowledgeBase.user_id == current_user.id))
    if owned is None:
        raise HTTPException(404, 'Knowledge base not found')
    from app.services.rag_service import index_health
    try:
        return await index_health(db, kb_id)
    except Exception as exc:
        logger.exception('Knowledge index health check failed')
        raise HTTPException(503, '索引数量检查暂不可用，请稍后重试或检查本地索引服务') from exc


@router.post("/{kb_id}/search-preview")
async def search_preview(
    kb_id: str,
    data: SearchPreviewRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    kb = await db.scalar(select(KnowledgeBase).where(
        KnowledgeBase.id == kb_id, KnowledgeBase.user_id == current_user.id))
    if kb is None:
        raise HTTPException(status_code=404, detail="Knowledge base not found")
    from app.services.rag_service import build_context, retrieval_status
    try:
        _, sources = await build_context(data.query.strip(), kb_id, data.top_k)
        search_status = await retrieval_status(db, kb_id, sources)
    except Exception as exc:
        logger.exception("Knowledge base search preview failed")
        raise HTTPException(503, "检索预览暂不可用，请检查文档索引后重试。") from exc
    return {"sources": sources, "total": len(sources), "status": search_status}


@router.put("/{kb_id}", response_model=KBResponse)
async def update_knowledge_base(
    kb_id: str,
    data: KBUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(KnowledgeBase).where(
            KnowledgeBase.id == kb_id,
            KnowledgeBase.user_id == current_user.id,
        )
    )
    kb = result.scalar_one_or_none()
    if not kb:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge base not found")

    if data.name is not None:
        kb.name = data.name
    if data.description is not None:
        kb.description = data.description

    await db.commit()
    await db.refresh(kb)
    return KBResponse.model_validate(kb)


@router.delete("/{kb_id}", status_code=status.HTTP_204_NO_CONTENT)
@index_locked("kb_id")
async def delete_knowledge_base(
    kb_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(KnowledgeBase).where(
            KnowledgeBase.id == kb_id,
            KnowledgeBase.user_id == current_user.id,
        )
    )
    kb = result.scalar_one_or_none()
    if not kb:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge base not found")

    storage_keys = (await db.scalars(select(Document.storage_key).where(Document.knowledge_base_id == kb_id))).all()
    await asyncio.to_thread(delete_collection, kb_id)
    from app.models.document_chunk import DocumentChunk
    from app.services.identifier_index import delete_chunk_identifiers
    await delete_chunk_identifiers(db, select(DocumentChunk.id).join(Document).where(Document.knowledge_base_id == kb_id))
    await db.delete(kb)
    await db.commit()
    for storage_key in set(storage_keys):
        try:
            still_used = await db.scalar(select(Document.id).where(
                Document.storage_key == storage_key).limit(1)) if storage_key else None
            if not still_used:
                await asyncio.to_thread(remove_stored_file, storage_key)
        except Exception:
            logger.exception("Could not remove deleted knowledge base upload: %s", kb_id)


@router.get("/{kb_id}/stats", response_model=KBStatsResponse)
async def get_knowledge_base_stats(
    kb_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(KnowledgeBase).where(
            KnowledgeBase.id == kb_id,
            KnowledgeBase.user_id == current_user.id,
        )
    )
    kb = result.scalar_one_or_none()
    if not kb:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge base not found")

    doc_count_result = await db.execute(
        select(func.count(Document.id)).where(Document.knowledge_base_id == kb_id)
    )
    doc_count = doc_count_result.scalar() or 0

    chunk_count_result = await db.execute(
        select(func.count(DocumentChunk.id))
        .join(Document, DocumentChunk.document_id == Document.id)
        .where(Document.knowledge_base_id == kb_id)
    )
    chunk_count = chunk_count_result.scalar() or 0

    conversation_count = await db.scalar(select(func.count(Conversation.id)).where(Conversation.knowledge_base_id == kb_id))
    return KBStatsResponse(
        conversation_count=conversation_count,
        id=kb.id,
        name=kb.name,
        document_count=doc_count,
        chunk_count=chunk_count,
    )


@router.post("/{kb_id}/clone", response_model=KBResponse, status_code=status.HTTP_201_CREATED)
async def clone_knowledge_base(
    kb_id: str,
    data: KBCloneRequest | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    new_kb = await copy_knowledge_base(db, kb_id, current_user.id, data.new_name if data else None)
    return KBResponse.model_validate(new_kb)


@router.post("/{kb_id}/merge", response_model=KBResponse)
async def merge_to_knowledge_base(
    kb_id: str,
    data: KBMergeRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    merged = await merge_knowledge_bases(db, data.source_ids, kb_id, current_user.id)
    return KBResponse.model_validate(merged)


@router.post("/{kb_id}/rebuild-index")
async def rebuild_index(
    kb_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    kb_result = await db.execute(
        select(KnowledgeBase).where(
            KnowledgeBase.id == kb_id,
            KnowledgeBase.user_id == current_user.id,
        )
    )
    if not kb_result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge base not found")
    total = await rebuild_vector_index(db, kb_id, current_user.id)
    return {"status": "ok", "chunks_indexed": total}


@router.get("/{kb_id}/chunks", response_model=ChunkPreviewResponse)
async def preview_chunks(
    kb_id: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    document_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    kb_result = await db.execute(
        select(KnowledgeBase).where(
            KnowledgeBase.id == kb_id,
            KnowledgeBase.user_id == current_user.id,
        )
    )
    if not kb_result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge base not found")
    result = await get_chunk_preview(db, kb_id, offset, limit, document_id)
    return ChunkPreviewResponse(**result)
