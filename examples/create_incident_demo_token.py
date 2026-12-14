"""Create one 30-day, KB-scoped read-only token without printing it.

Run from backend/: python ../examples/create_incident_demo_token.py <temporary-output-path>
Pass that file to AgentFlow's connect_incident_rag.py and then remove it.
"""

import asyncio
import hashlib
import json
import os
import secrets
import sys
import time
from pathlib import Path

from sqlalchemy import func, select

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.database import async_session
from app.models.knowledge_access_token import KnowledgeAccessToken
from app.models.knowledge_base import KnowledgeBase
from app.models.user import User


async def main(output_path: Path) -> None:
    if output_path.exists():
        raise RuntimeError("Temporary token file already exists")
    async with async_session() as db:
        user = await db.scalar(select(User).where(User.username == "wwxw"))
        if user is None:
            raise RuntimeError("Local wwxw account is missing")
        kb = await db.scalar(select(KnowledgeBase).where(
            KnowledgeBase.user_id == user.id,
            KnowledgeBase.name == "示例｜支付故障复盘知识库"))
        if kb is None:
            raise RuntimeError("Install the incident knowledge base first")
        active_count = await db.scalar(select(func.count(KnowledgeAccessToken.id)).where(
            KnowledgeAccessToken.knowledge_base_id == kb.id,
            KnowledgeAccessToken.user_id == user.id,
            KnowledgeAccessToken.revoked_at_epoch.is_(None),
            KnowledgeAccessToken.expires_at_epoch > int(time.time())))
        if active_count >= 10:
            raise RuntimeError("Demo KB already has the maximum number of active tokens")
        raw = "rfkb_" + secrets.token_urlsafe(32)
        row = KnowledgeAccessToken(user_id=user.id, knowledge_base_id=kb.id,
            name="AgentFlow 事故示例（30 天）", token_hash=hashlib.sha256(raw.encode()).hexdigest(),
            expires_at_epoch=int(time.time()) + 30 * 24 * 60 * 60)
        with output_path.open("x", encoding="utf-8") as handle:
            json.dump({"knowledge_base_id": kb.id, "token": raw}, handle)
        os.chmod(output_path, 0o600)
        try:
            db.add(row)
            await db.commit()
        except Exception:
            output_path.unlink(missing_ok=True)
            raise
        print(f"Created read-only token for demo KB {kb.id}; secret written to temporary file")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: create_incident_demo_token.py <temporary-output-path>")
    asyncio.run(main(Path(sys.argv[1]).resolve()))
