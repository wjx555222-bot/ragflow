from datetime import datetime
from sqlalchemy import String, Text, DateTime, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base
from app.models.user import gen_uuid


class KnowledgeBase(Base):
    __tablename__ = "knowledge_bases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)

    user: Mapped["User"] = relationship("User", back_populates="knowledge_bases")
    documents: Mapped[list["Document"]] = relationship(
        "Document", back_populates="knowledge_base", cascade="all, delete-orphan"
    )
    conversations: Mapped[list["Conversation"]] = relationship(
        "Conversation", back_populates="knowledge_base", cascade="all, delete-orphan"
    )


from sqlalchemy import select
from sqlalchemy.orm import column_property
from app.models.document import Document
from app.models.document_chunk import DocumentChunk

KnowledgeBase.document_count = column_property(
    select(func.count(Document.id)).where(Document.knowledge_base_id == KnowledgeBase.id)
    .correlate_except(Document).scalar_subquery()
)
KnowledgeBase.chunk_count = column_property(
    select(func.count(DocumentChunk.id)).join(Document, DocumentChunk.document_id == Document.id)
    .where(Document.knowledge_base_id == KnowledgeBase.id)
    .correlate_except(Document, DocumentChunk).scalar_subquery()
)
