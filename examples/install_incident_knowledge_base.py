"""Install and index the synthetic incident knowledge base for the local user.

Run from backend/: python ../examples/install_incident_knowledge_base.py
"""

import asyncio
import shutil
import sys
import uuid
from pathlib import Path

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.config import settings
from app.core.database import async_session
from app.core.storage import stored_file_path
from app.models.document import Document
from app.models.knowledge_base import KnowledgeBase
from app.models.user import User
from app.services.document_service import process_document
from app.services.rag_service import build_context


NAME = "示例｜支付故障复盘知识库"


async def main() -> None:
    source_dir = Path(__file__).resolve().parent / "incident_response"
    async with async_session() as db:
        user = await db.scalar(select(User).where(User.username == "wwxw"))
        if user is None:
            raise RuntimeError("Local wwxw account is missing")
        kb = await db.scalar(select(KnowledgeBase).where(
            KnowledgeBase.user_id == user.id, KnowledgeBase.name == NAME))
        if kb is None:
            kb = KnowledgeBase(user_id=user.id, name=NAME,
                               description="三份虚构资料：响应手册、事件时间线与后续任务。可练习多文档检索、引用和证据缺口判断。")
            db.add(kb)
            await db.commit()
            await db.refresh(kb)
        kb_id = kb.id
        docs = list(source_dir.glob("*.md"))
        for source in docs:
            doc = await db.scalar(select(Document).where(
                Document.knowledge_base_id == kb_id, Document.filename == source.name))
            if doc is None:
                storage_key = f"{uuid.uuid4()}.md"
                destination = Path(stored_file_path(storage_key))
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination)
                doc = Document(knowledge_base_id=kb_id, filename=source.name,
                               storage_key=storage_key, file_type="md", file_size=source.stat().st_size)
                db.add(doc)
                await db.commit()
                await db.refresh(doc)
            if doc.status != "ready":
                await process_document(db, doc.id, stored_file_path(doc.storage_key), "md")
                await db.refresh(doc)
            print(f"{doc.filename}: {doc.status}, {doc.chunks_count} chunks")
            if doc.status != "ready":
                raise RuntimeError(f"Could not index {doc.filename}")
        _, sources = await build_context("为什么此次支付故障定为 P1？恢复检查和证据缺口是什么？", kb_id, 5)
        if not sources:
            raise RuntimeError("Search returned no source excerpts")
        print(f"knowledge_base_id={kb_id} search_sources={len(sources)}")


if __name__ == "__main__":
    asyncio.run(main())
