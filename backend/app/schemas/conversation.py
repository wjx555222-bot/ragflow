from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


class SourceChunk(BaseModel):
    chunk_id: str
    document_id: str | None = None
    document_name: str
    content: str
    score: float
    page_number: int | None = None
    sheet_name: str | None = None
    row_start: int | None = None
    row_end: int | None = None
    matched_identifiers: list[str] = Field(default_factory=list)
    retrieval_method: Literal['semantic', 'identifier', 'keyword', 'hybrid'] = 'semantic'


class ConversationCreate(BaseModel):
    knowledge_base_id: str
    title: str = Field(default="New Conversation", max_length=500)
    first_message: str | None = None


class ConversationUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=500)


class ConversationResponse(BaseModel):
    message_count: int
    id: str
    user_id: str
    knowledge_base_id: str
    title: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ConversationListResponse(BaseModel):
    total: int
    items: list[ConversationResponse]


class ChatRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000, pattern=r"\S")
    stream: bool = True


class ChatStreamChunk(BaseModel):
    type: str
    content: str = ""
    sources: list[SourceChunk] = Field(default_factory=list)
    conversation_id: str = ""
    conversation_title: str = ""
    citation_check: dict | None = None


class MessageResponse(BaseModel):
    id: str
    conversation_id: str
    role: str
    content: str
    sources: str
    citation_check: dict | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class ConversationDetailResponse(ConversationResponse):
    messages: list[MessageResponse] = Field(default_factory=list)


class FeedbackCreate(BaseModel):
    message_id: str
    rating: str = Field(..., pattern="^(positive|negative)$")
    comment: str = Field(default="")


class FeedbackResponse(BaseModel):
    id: str
    message_id: str
    user_id: str
    rating: str
    comment: str
    created_at: datetime

    model_config = {"from_attributes": True}
