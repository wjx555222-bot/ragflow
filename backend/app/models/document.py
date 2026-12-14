from datetime import datetime
import json
from sqlalchemy import String, Integer, DateTime, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base
from app.models.user import gen_uuid


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    knowledge_base_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("knowledge_bases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    storage_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    file_type: Mapped[str] = mapped_column(String(50), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="processing", nullable=False)
    chunks_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)

    knowledge_base: Mapped["KnowledgeBase"] = relationship("KnowledgeBase", back_populates="documents")
    chunks: Mapped[list["DocumentChunk"]] = relationship(
        "DocumentChunk", back_populates="document", cascade="all, delete-orphan"
    )
    replaced_versions: Mapped[list['DocumentRevision']] = relationship(foreign_keys='DocumentRevision.previous_id',cascade='all, delete-orphan')
    replacement_history: Mapped[list['DocumentRevision']] = relationship(foreign_keys='DocumentRevision.current_id',cascade='all, delete-orphan')
    extraction_audit: Mapped['DocumentExtractionAudit | None'] = relationship(lazy='selectin',cascade='all, delete-orphan',uselist=False)

    @property
    def extraction_warnings(self):
        return json.loads(self.extraction_audit.warnings) if self.extraction_audit else []

    @property
    def extraction_state(self):
        return 'failed' if self.status=='error' else 'unknown' if self.extraction_audit is None else 'partial' if self.extraction_warnings else 'complete'


class DocumentExtractionAudit(Base):
    __tablename__='document_extraction_audits'
    document_id: Mapped[str]=mapped_column(String(36),ForeignKey('documents.id',ondelete='CASCADE'),primary_key=True)
    warnings: Mapped[str]=mapped_column(String(4000),default='[]')


class DocumentRevision(Base):
    __tablename__='document_revisions'
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=gen_uuid)
    previous_id: Mapped[str]=mapped_column(String(36),ForeignKey('documents.id',ondelete='CASCADE'),index=True)
    current_id: Mapped[str]=mapped_column(String(36),ForeignKey('documents.id',ondelete='CASCADE'),index=True)
    created_at: Mapped[datetime]=mapped_column(DateTime,default=datetime.utcnow,server_default=func.now())
