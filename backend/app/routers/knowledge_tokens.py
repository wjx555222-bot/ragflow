"""Owner-managed, read-only tokens for one knowledge base at a time."""

import hashlib
import asyncio
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user
from app.core.database import get_db
from app.core.logging import get_logger
from app.models.knowledge_access_token import KnowledgeAccessToken
from app.models.knowledge_base import KnowledgeBase
from app.models.user import User
from app.schemas.knowledge_base import SearchPreviewRequest

router = APIRouter(prefix="/api/knowledge_bases", tags=["knowledge_access_tokens"])
bearer = HTTPBearer(auto_error=False)
logger = get_logger(__name__)
_search_slots = asyncio.Semaphore(4)


class TokenCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100, pattern=r"\S")
    expires_in_days: int = Field(default=7, ge=1, le=30)


def _public(row: KnowledgeAccessToken) -> dict:
    return {"id": row.id, "name": row.name,
            "knowledge_base_id": row.knowledge_base_id,
            "expires_at_epoch": row.expires_at_epoch,
            "revoked_at_epoch": row.revoked_at_epoch,
            "created_at": row.created_at}


async def _owned_kb(db: AsyncSession, user_id: str, kb_id: str) -> None:
    exists = await db.scalar(select(KnowledgeBase.id).where(
        KnowledgeBase.id == kb_id, KnowledgeBase.user_id == user_id))
    if exists is None:
        raise HTTPException(404, "Knowledge base not found")


@router.post("/{kb_id}/access-tokens", status_code=201)
async def create_access_token(kb_id: str, data: TokenCreate,
                              db: AsyncSession = Depends(get_db),
                              user: User = Depends(get_current_user)):
    await _owned_kb(db, user.id, kb_id)
    now = int(time.time())
    active_count = await db.scalar(select(func.count(KnowledgeAccessToken.id)).where(
        KnowledgeAccessToken.knowledge_base_id == kb_id,
        KnowledgeAccessToken.user_id == user.id,
        KnowledgeAccessToken.revoked_at_epoch.is_(None),
        KnowledgeAccessToken.expires_at_epoch > now))
    if active_count >= 10:
        raise HTTPException(409, "此知识库的有效访问令牌已达上限，请先撤销旧令牌")
    raw = "rfkb_" + secrets.token_urlsafe(32)
    row = KnowledgeAccessToken(
        user_id=user.id, knowledge_base_id=kb_id, name=data.name.strip(),
        token_hash=hashlib.sha256(raw.encode()).hexdigest(),
        expires_at_epoch=now + data.expires_in_days * 24 * 60 * 60)
    db.add(row)
    await db.commit()
    return {**_public(row), "token": raw}


@router.get("/{kb_id}/access-tokens")
async def list_access_tokens(kb_id: str, db: AsyncSession = Depends(get_db),
                             user: User = Depends(get_current_user)):
    await _owned_kb(db, user.id, kb_id)
    rows = (await db.scalars(select(KnowledgeAccessToken).where(
        KnowledgeAccessToken.knowledge_base_id == kb_id,
        KnowledgeAccessToken.user_id == user.id).order_by(
            KnowledgeAccessToken.created_at.desc()))).all()
    return {"items": [_public(row) for row in rows], "total": len(rows)}


@router.delete("/{kb_id}/access-tokens/{token_id}", status_code=204)
async def revoke_access_token(kb_id: str, token_id: str,
                              db: AsyncSession = Depends(get_db),
                              user: User = Depends(get_current_user)):
    await _owned_kb(db, user.id, kb_id)
    row = await db.scalar(select(KnowledgeAccessToken).where(
        KnowledgeAccessToken.id == token_id,
        KnowledgeAccessToken.knowledge_base_id == kb_id,
        KnowledgeAccessToken.user_id == user.id))
    if row is None:
        raise HTTPException(404, "访问令牌不存在")
    if row.revoked_at_epoch is None:
        row.revoked_at_epoch = int(time.time())
        await db.commit()


@router.post("/{kb_id}/search-agent")
async def search_with_access_token(
    kb_id: str, data: SearchPreviewRequest,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
):
    if (credentials is None or not credentials.credentials.startswith("rfkb_")
            or len(credentials.credentials) > 100):
        raise HTTPException(401, "需要知识库只读访问令牌")
    digest = hashlib.sha256(credentials.credentials.encode()).hexdigest()
    row = await db.scalar(select(KnowledgeAccessToken)
        .join(KnowledgeBase, KnowledgeAccessToken.knowledge_base_id == KnowledgeBase.id)
        .join(User, KnowledgeAccessToken.user_id == User.id)
        .where(KnowledgeAccessToken.token_hash == digest,
               KnowledgeAccessToken.knowledge_base_id == kb_id,
               KnowledgeAccessToken.revoked_at_epoch.is_(None),
               KnowledgeAccessToken.expires_at_epoch > int(time.time()),
               KnowledgeBase.user_id == KnowledgeAccessToken.user_id,
               User.is_active.is_(True)))
    if row is None:
        raise HTTPException(401, "访问令牌无效、已过期或无权使用此知识库")
    from app.services.rag_service import build_context, retrieval_status
    try:
        await asyncio.wait_for(_search_slots.acquire(), timeout=1)
    except TimeoutError:
        raise HTTPException(429, "知识检索繁忙，请稍后重试。") from None
    try:
        async with asyncio.timeout(30):
            _, sources = await build_context(data.query.strip(), kb_id, data.top_k)
            search_status = await retrieval_status(db, kb_id, sources)
    except TimeoutError:
        raise HTTPException(503, "知识检索超时，请稍后重试。") from None
    except Exception as exc:
        logger.exception("Agent knowledge search failed")
        raise HTTPException(503, "检索暂不可用，请检查文档索引后重试。") from exc
    finally:
        _search_slots.release()
    return {"sources": sources, "total": len(sources), "status": search_status}
