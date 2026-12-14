from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


class KBCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: str = Field(default="", max_length=2000)


class KBUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)


class KBResponse(BaseModel):
    document_count: int
    chunk_count: int
    id: str
    user_id: str
    name: str
    description: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class KBListResponse(BaseModel):
    total: int
    items: list[KBResponse]


class KBStatsResponse(BaseModel):
    conversation_count: int
    id: str
    name: str
    document_count: int
    chunk_count: int


class KBCloneRequest(BaseModel):
    new_name: str | None = None


class KBMergeRequest(BaseModel):
    source_ids: list[str]
    target_id: str


class ChunkPreviewItem(BaseModel):
    chunk_id: str
    document_name: str
    chunk_index: int
    content: str
    full_length: int
    created_at: str | None = None


class ChunkPreviewResponse(BaseModel):
    chunks: list[ChunkPreviewItem]
    total: int


class SearchPreviewRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000, pattern=r"\S")
    top_k: int = Field(default=5, ge=1, le=10)


class IndexHealthResponse(BaseModel):
    ready_chunks: int = Field(ge=0)
    vectors: int = Field(ge=0)
    processing_documents: int = Field(ge=0)
    status: Literal['processing', 'counts_match', 'counts_mismatch']
    checked_at: datetime
    scope: Literal['count_comparison_not_content_or_answer_validation']
