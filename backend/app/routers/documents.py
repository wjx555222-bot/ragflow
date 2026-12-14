from app.core.index_lock import index_locked
from app.core.storage import stored_file_path, remove_stored_file
import os
import uuid
import asyncio
from pathlib import Path
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.core.database import get_db
from app.core.auth import get_current_user
from app.core.config import settings
from app.core.logging import get_logger
from app.models.user import User
from app.models.document import Document
from app.models.document_chunk import DocumentChunk
from app.models.knowledge_base import KnowledgeBase
from app.schemas.document import DocumentResponse, DocumentListResponse, DocumentUploadResponse
from app.services.document_service import process_document
from app.services.vector_store import delete_document_chunks

logger = get_logger(__name__)
router = APIRouter(tags=["documents"])

ALLOWED_EXTENSIONS = {
    "pdf", "docx", "txt", "md", "csv", "xlsx", "json", "xml",
}


def get_file_type(filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "unknown"
    return ext


@router.post("/{kb_id}/upload", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED, include_in_schema=False)
@router.post("/{kb_id}/documents", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(
    kb_id: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    background_tasks: BackgroundTasks = None,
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

    if not file.filename:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No file provided")

    file_type = get_file_type(file.filename)
    if file_type not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type: {file_type}. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    max_size = settings.max_upload_size_mb * 1024 * 1024
    content = await file.read(max_size + 1)
    file_size = len(content)
    if file_size > max_size:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File size exceeds {settings.max_upload_size_mb}MB limit",
        )

    os.makedirs(settings.upload_dir, exist_ok=True)
    safe_filename = f"{uuid.uuid4()}.{file_type}"
    file_path = stored_file_path(safe_filename)
    await asyncio.to_thread(Path(file_path).write_bytes, content)

    doc = Document(
        knowledge_base_id=kb_id,
        filename=file.filename,
        storage_key=safe_filename,
        file_type=file_type,
        file_size=file_size,
        status="processing",
    )
    db.add(doc)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        await asyncio.to_thread(remove_stored_file, safe_filename)
        raise
    await db.refresh(doc)

    background_tasks.add_task(_process_document_task, doc.id, file_path, file_type)

    return DocumentResponse.model_validate(doc)


@router.post("/{kb_id}/batch-upload", status_code=status.HTTP_201_CREATED)
async def batch_upload_documents(
    kb_id: str,
    files: List[UploadFile] = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    background_tasks: BackgroundTasks = None,
):
    if not files or len(files) > 20:
        raise HTTPException(422, "每次最多上传 20 个文件")
    result = await db.execute(
        select(KnowledgeBase).where(
            KnowledgeBase.id == kb_id,
            KnowledgeBase.user_id == current_user.id,
        )
    )
    kb = result.scalar_one_or_none()
    if not kb:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge base not found")

    uploaded = []
    errors = []
    stored_keys = []
    max_size = settings.max_upload_size_mb * 1024 * 1024

    for file_upload in files:
        if not file_upload.filename:
            errors.append({"filename": "unknown", "error": "No filename"})
            continue
        file_type = get_file_type(file_upload.filename)
        if file_type not in ALLOWED_EXTENSIONS:
            errors.append({"filename": file_upload.filename, "error": f"Unsupported type: {file_type}"})
            continue

        content = await file_upload.read(max_size + 1)
        if len(content) > max_size:
            errors.append({"filename": file_upload.filename, "error": f"Exceeds {settings.max_upload_size_mb}MB limit"})
            continue

        os.makedirs(settings.upload_dir, exist_ok=True)
        safe_filename = f"{uuid.uuid4()}.{file_type}"
        file_path_item = stored_file_path(safe_filename)
        await asyncio.to_thread(Path(file_path_item).write_bytes, content)
        stored_keys.append(safe_filename)

        doc = Document(
            knowledge_base_id=kb_id,
            filename=file_upload.filename,
            storage_key=safe_filename,
            file_type=file_type,
            file_size=len(content),
            status="processing",
        )
        db.add(doc)
        try:
            await db.flush()
            await db.refresh(doc)
        except Exception:
            await db.rollback()
            for storage_key in stored_keys:
                await asyncio.to_thread(remove_stored_file, storage_key)
            raise

        background_tasks.add_task(_process_document_task, doc.id, file_path_item, file_type)
        uploaded.append({"id": doc.id, "filename": file_upload.filename, "file_type": file_type, "status": "processing"})

    try:
        await db.commit()
    except Exception:
        await db.rollback()
        for storage_key in stored_keys:
            await asyncio.to_thread(remove_stored_file, storage_key)
        raise
    return {"uploaded": uploaded, "errors": errors, "total": len(uploaded) + len(errors)}


async def _process_document_task(document_id: str, file_path: str, file_type: str):
    from app.core.database import async_session
    async with async_session() as db:
        await process_document(db, document_id, file_path, file_type)


@router.get("/{kb_id}/documents", response_model=DocumentListResponse)
async def list_documents(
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

    docs_result = await db.execute(
        select(Document)
        .where(Document.knowledge_base_id == kb_id)
        .order_by(Document.created_at.desc())
    )
    docs = docs_result.scalars().all()
    return DocumentListResponse(
        total=len(docs),
        items=[DocumentResponse.model_validate(d) for d in docs],
    )


@router.get("/{kb_id}/{doc_id}", response_model=DocumentResponse, include_in_schema=False)
@router.get("/{kb_id}/documents/{doc_id}", response_model=DocumentResponse)
async def get_document(
    kb_id: str,
    doc_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Document).where(
            Document.id == doc_id,
            Document.knowledge_base_id == kb_id,
        )
    )
    doc = result.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    kb_result = await db.execute(
        select(KnowledgeBase).where(
            KnowledgeBase.id == kb_id,
            KnowledgeBase.user_id == current_user.id,
        )
    )
    if not kb_result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge base not found")

    return DocumentResponse.model_validate(doc)


@router.delete("/{kb_id}/{doc_id}", status_code=status.HTTP_204_NO_CONTENT, include_in_schema=False)
@router.delete("/{kb_id}/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
@index_locked("kb_id")
async def delete_document(
    kb_id: str,
    doc_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Document).where(
            Document.id == doc_id,
            Document.knowledge_base_id == kb_id,
        )
    )
    doc = result.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    kb_result = await db.execute(
        select(KnowledgeBase).where(
            KnowledgeBase.id == kb_id,
            KnowledgeBase.user_id == current_user.id,
        )
    )
    if not kb_result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge base not found")

    await asyncio.to_thread(delete_document_chunks, kb_id, doc_id)
    storage_key = doc.storage_key
    from app.models.document_chunk import DocumentChunk
    from app.services.identifier_index import delete_chunk_identifiers
    await delete_chunk_identifiers(db, select(DocumentChunk.id).where(DocumentChunk.document_id == doc_id))
    await db.delete(doc)
    await db.commit()
    try:
        still_used = await db.scalar(select(Document.id).where(
            Document.storage_key == storage_key).limit(1)) if storage_key else None
        if not still_used:
            await asyncio.to_thread(remove_stored_file, storage_key)
    except Exception:
        logger.exception("Could not remove deleted document upload: %s", doc_id)


@router.post("/{kb_id}/{doc_id}/reprocess", response_model=DocumentResponse, include_in_schema=False)
@router.post("/{kb_id}/documents/{doc_id}/reprocess", response_model=DocumentResponse)
@index_locked("kb_id")
async def reprocess_document(
    kb_id: str,
    doc_id: str,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Document).where(
            Document.id == doc_id,
            Document.knowledge_base_id == kb_id,
        )
    )
    doc = result.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    kb_result = await db.execute(
        select(KnowledgeBase).where(
            KnowledgeBase.id == kb_id,
            KnowledgeBase.user_id == current_user.id,
        )
    )
    if not kb_result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge base not found")

    file_path = stored_file_path(doc.storage_key)
    if doc.status == 'superseded':
        raise HTTPException(409,'此资料为历史版本，请先通过版本切换明确恢复，不能重新解析后自动生效。')
    if not os.path.isfile(file_path):
        raise HTTPException(409, "Original file is missing; upload this document again")

    from sqlalchemy import update
    await db.execute(
        update(Document).where(Document.id == doc_id).values(status="processing")
    )
    await db.commit()

    background_tasks.add_task(_process_document_task, doc.id, file_path, doc.file_type)

    await db.refresh(doc)
    return DocumentResponse.model_validate(doc)
