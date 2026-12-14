from datetime import datetime
from sqlalchemy import String, Integer, Text, DateTime, ForeignKey, func, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base
from app.models.user import gen_uuid


class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    chunk_metadata: Mapped[str] = mapped_column("metadata", Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)

    document: Mapped["Document"] = relationship("Document", back_populates="chunks")


class ChunkIdentifier(Base):
    """Exact, case-sensitive terms; an empty term marks an indexed chunk with no terms."""
    __tablename__ = 'chunk_identifiers'
    __table_args__ = (Index('ix_chunk_identifiers_term', 'identifier', 'chunk_id'),)

    chunk_id: Mapped[str] = mapped_column(String(36), ForeignKey('document_chunks.id', ondelete='CASCADE'), primary_key=True)
    identifier: Mapped[str] = mapped_column(String(64), primary_key=True)


class ChunkKeyword(Base):
    """Derived bilingual keyword postings; empty term is the backfill marker."""
    __tablename__ = 'chunk_keywords'
    __table_args__ = (Index('ix_chunk_keywords_term', 'term', 'chunk_id'),)
    chunk_id: Mapped[str] = mapped_column(String(36), ForeignKey('document_chunks.id', ondelete='CASCADE'), primary_key=True)
    term: Mapped[str] = mapped_column(String(64), primary_key=True)
