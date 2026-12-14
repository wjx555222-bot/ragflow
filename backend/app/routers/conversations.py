from app.core.model_connections import resolve_connection
from app.core.model_config import validate_model_config, ModelConfigurationError, model_error_message
import json
import re
from contextlib import aclosing
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from app.core.database import get_db
from app.core.auth import get_current_user
from app.core.logging import get_logger
from app.models.user import User
from app.models.knowledge_base import KnowledgeBase
from app.models.conversation import Conversation, Message
from app.schemas.conversation import (
    ConversationCreate,
    ConversationUpdate,
    ConversationResponse,
    ConversationListResponse,
    ConversationDetailResponse,
    MessageResponse,
    ChatRequest,
    FeedbackCreate,
    FeedbackResponse,
)
from app.services.rag_service import build_context, retrieval_status, stream_rag_response, generate_conversation_title, RAG_SYSTEM_PROMPT
from app.services.citation_checks import citation_check
from app.core.config import settings

MAX_HISTORY_MESSAGES = 20
MAX_HISTORY_CHARS = 40_000

FOLLOWUP_PREFIX = re.compile(
    r"^(?:那|那么|这个|这些|它|他|她|其|其中|上述|上面|前面|刚才|继续|还有|再|对应|同一|"
    r"what about\b|how about\b|and\b|it\b|its\b|they\b|their\b|that\b|those\b)",
    re.IGNORECASE,
)


def retrieval_query(query: str, previous_user_query: str | None) -> str:
    """Carry the subject into a short follow-up without an extra model request."""
    current = query.strip()
    previous = (previous_user_query or "").strip()
    if previous and len(current) <= 120 and FOLLOWUP_PREFIX.match(current):
        return f"{previous[:300]}\n追问：{current}"
    return current


def recent_history(messages: list[Message]) -> list[dict]:
    """Send recent conversation context while retaining full records in storage."""
    selected = []
    remaining = MAX_HISTORY_CHARS
    for message in reversed(messages[-40:]):
        if len(selected) >= MAX_HISTORY_MESSAGES or len(message.content) > remaining:
            break
        selected.append({"role": message.role, "content": message.content})
        remaining -= len(message.content)
    return list(reversed(selected))

logger = get_logger(__name__)
router = APIRouter(tags=["conversations"])


def _message_to_response(msg: Message) -> MessageResponse:
    try:
        sources = json.loads(msg.sources or "[]")
    except (TypeError, ValueError):
        sources = []
    source_count = len(sources) if isinstance(sources, list) else 0
    return MessageResponse(
        id=msg.id,
        conversation_id=msg.conversation_id,
        role=msg.role,
        content=msg.content,
        sources=msg.sources,
        citation_check=citation_check(msg.content, source_count) if msg.role == "assistant" else None,
        created_at=msg.created_at,
    )


@router.get("", response_model=ConversationListResponse)
async def list_conversations(
    knowledge_base_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Conversation)
        .where(Conversation.user_id == current_user.id)
        .where(Conversation.knowledge_base_id == knowledge_base_id if knowledge_base_id else True)
        .order_by(Conversation.updated_at.desc())
    )
    items = result.scalars().all()
    return ConversationListResponse(
        total=len(items),
        items=[ConversationResponse.model_validate(item) for item in items],
    )


@router.post("", response_model=ConversationResponse, status_code=status.HTTP_201_CREATED)
async def create_conversation(
    data: ConversationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    kb_result = await db.execute(
        select(KnowledgeBase).where(
            KnowledgeBase.id == data.knowledge_base_id,
            KnowledgeBase.user_id == current_user.id,
        )
    )
    if not kb_result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge base not found")

    conv = Conversation(
        user_id=current_user.id,
        knowledge_base_id=data.knowledge_base_id,
        title=data.title,
    )
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    return ConversationResponse.model_validate(conv)


@router.get("/{conv_id}", response_model=ConversationDetailResponse)
async def get_conversation(
    conv_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conv_id,
            Conversation.user_id == current_user.id,
        )
    )
    conv = result.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    msgs_result = await db.execute(
        select(Message)
        .where(Message.conversation_id == conv_id)
        .order_by(Message.created_at, Message.id)
    )
    messages = msgs_result.scalars().all()

    return ConversationDetailResponse(
        **ConversationResponse.model_validate(conv).model_dump(),
        messages=[_message_to_response(m) for m in messages],
    )


@router.patch("/{conv_id}", response_model=ConversationResponse)
async def rename_conversation(
    conv_id: str,
    data: ConversationUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conv = await db.scalar(select(Conversation).where(
        Conversation.id == conv_id, Conversation.user_id == current_user.id))
    if conv is None:
        raise HTTPException(404, "Conversation not found")
    conv.title = data.title
    await db.commit()
    await db.refresh(conv)
    return ConversationResponse.model_validate(conv)


@router.delete("/{conv_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conv_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conv_id,
            Conversation.user_id == current_user.id,
        )
    )
    conv = result.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    await db.delete(conv)
    await db.commit()


@router.post("/{conv_id}/chat")
async def chat_with_knowledge_base(
    conv_id: str,
    data: ChatRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conv_id,
            Conversation.user_id == current_user.id,
        )
    )
    conv = result.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    # Prepare retrieval before committing messages: a failed lookup did not start a chat.
    previous_user_query = None
    if len(data.query.strip()) <= 120 and FOLLOWUP_PREFIX.match(data.query.strip()):
        previous_user_query = await db.scalar(select(Message.content).where(
            Message.conversation_id == conv_id, Message.role == "user")
            .order_by(Message.created_at.desc(), Message.id.desc()).limit(1))
    try:
        context_text, sources = await build_context(
            query=retrieval_query(data.query, previous_user_query), kb_id=conv.knowledge_base_id)
        search_status = await retrieval_status(db, conv.knowledge_base_id, sources) if not sources else "matched"
    except ImportError as exc:
        logger.exception("Retrieval dependency unavailable")
        raise HTTPException(503, "知识库检索组件未就绪，请联系管理员完成依赖安装和模型配置后重试。") from exc
    except Exception as exc:
        logger.exception("Knowledge base retrieval failed")
        raise HTTPException(503, "知识库检索暂不可用，请稍后重试或联系管理员检查索引和模型服务。") from exc

    connection = None
    if sources:
        try:
            connection = await resolve_connection(db, current_user.id, "conversation", conv.id)
            if connection is None:
                validate_model_config(settings.deepseek_api_key, settings.deepseek_base_url, settings.deepseek_model)
        except ModelConfigurationError as exc:
            raise HTTPException(503, str(exc)) from exc

    user_msg = Message(
        conversation_id=conv_id,
        role="user",
        content=data.query,
    )
    db.add(user_msg)
    await db.commit()
    await db.refresh(user_msg)

    msgs_result = await db.execute(
        select(Message)
        .where(Message.conversation_id == conv_id)
        .order_by(Message.created_at.desc(), Message.id.desc()).limit(40)
    )
    all_msgs = list(reversed(msgs_result.scalars().all()))

    history = recent_history(all_msgs[:-1]) if sources else []

    is_first_message = len(all_msgs) == 1
    assistant_msg = Message(
        conversation_id=conv_id,
        role="assistant",
        content="",
        sources=json.dumps(sources),
    )
    db.add(assistant_msg)
    await db.commit()
    await db.refresh(assistant_msg)

    async def response_events():
        import asyncio
        import anyio
        from app.core.database import async_session
        full_response = ""
        error = None
        complete = False
        assistant_id = assistant_msg.id
        try:
            if not sources:
                full_response = {
                    "no_indexed_chunks": "当前知识库还没有可检索的文档片段，无法据此回答。请先上传文档并等待处理完成；如果处理失败，请检查文档状态后重试。",
                    "index_needs_rebuild": "知识库已有文档片段，但检索索引缺失，暂时无法据此回答。请在知识库页面重建索引后重试。",
                    "no_relevant_match": "当前知识库没有找到与这个问题足够相关的可引用资料，无法据此回答。请换一种问法，或补充相关文档。",
                }.get(search_status, "当前知识库没有找到可引用的资料，无法据此回答。请检查文档和检索结果。")
                yield {"type": "text", "content": full_response}
                complete = True
            else:
                async with asyncio.timeout(120):
                    async with aclosing(stream_rag_response(
                        system_prompt=RAG_SYSTEM_PROMPT, model=settings.deepseek_model,
                        query=data.query, context=context_text, history=history,
                        **({"connection": connection} if connection else {}),
                    )) as model_stream:
                        async for chunk in model_stream:
                            if chunk["type"] == "error":
                                raise RuntimeError(chunk.get("content") or "Generation failed")
                            if chunk["type"] == "text":
                                full_response += chunk["content"]
                                yield chunk
                            if chunk["type"] == "done":
                                complete = True
                                break
                    if not complete:
                        raise RuntimeError("Model stream ended before completion")
        except Exception as exc:
            logger.warning("Chat generation failed (%s)", type(exc).__name__)
            error = model_error_message(exc)
        finally:
            # Client disconnect cancellation must not discard already generated text.
            with anyio.CancelScope(shield=True):
                async with async_session() as session:
                    saved_content = full_response if complete else full_response + "\n\n[回答未完成]"
                    await session.execute(update(Message).where(Message.id == assistant_id).values(
                        content=saved_content, sources=json.dumps(sources)))
                    values = {"updated_at": datetime.utcnow()}
                    if complete and is_first_message:
                        values["title"] = data.query[:60]
                    await session.execute(update(Conversation).where(Conversation.id == conv_id).values(**values))
                    await session.commit()
        if error:
            yield {"type": "error", "content": error}
        else:
            yield {"type": "done", "content": "", "sources": sources,
                   "citation_check": citation_check(full_response, len(sources)),
                   "conversation_id": conv_id, "message_id": assistant_id}

    if data.stream:
        async def event_generator():
            from contextlib import aclosing
            async with aclosing(response_events()) as events:
                async for event in events:
                    yield f"data: {json.dumps(event)}\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(event_generator(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    content = ""
    async for event in response_events():
        if event["type"] == "text":
            content += event["content"]
        elif event["type"] == "error":
            raise HTTPException(502, event["content"])
    return {"conversation_id": conv_id, "message_id": assistant_msg.id,
            "role": "assistant", "content": content, "sources": sources,
            "citation_check": citation_check(content, len(sources))}


@router.post("/{conv_id}/messages/{msg_id}/feedback", response_model=FeedbackResponse, status_code=status.HTTP_201_CREATED)
async def submit_feedback(
    conv_id: str,
    msg_id: str,
    data: FeedbackCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conv_id,
            Conversation.user_id == current_user.id,
        )
    )
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    msg_result = await db.execute(select(Message).where(Message.id == msg_id, Message.conversation_id == conv_id))
    if not msg_result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")

    from app.models.feedback import Feedback
    fb = Feedback(message_id=msg_id, user_id=current_user.id, rating=data.rating, comment=data.comment)
    db.add(fb)
    await db.commit()
    await db.refresh(fb)
    return FeedbackResponse.model_validate(fb)


@router.get("/{conv_id}/export")
async def export_conversation(
    conv_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conv_id,
            Conversation.user_id == current_user.id,
        )
    )
    conv = result.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    msgs_result = await db.execute(
        select(Message)
        .where(Message.conversation_id == conv_id)
        .order_by(Message.created_at, Message.id)
    )
    messages = msgs_result.scalars().all()

    export_lines = [f"# {conv.title}", f"Date: {conv.created_at.isoformat()}", "",
                    '引用编号检查只核对编号范围，不证明原文支持说法；片段是检索时保存的资料，不代表完整文档。', '']
    for msg in messages:
        role_label = "User" if msg.role == "user" else "Assistant"
        export_lines.append(f"## {role_label}")
        export_lines.append(msg.content)
        if msg.role == 'assistant':
            checked = _message_to_response(msg).citation_check
            if checked['invalid_numbers']:
                export_lines.append('\n引用检查：找不到来源编号 ' + ', '.join(map(str,checked['invalid_numbers'])) + '，请复核这些说法。')
            elif checked['status'] == 'no_citations':
                export_lines.append('\n引用检查：回答没有明确的来源编号，不能据此判断资料支持情况。')
            else:
                export_lines.append('\n引用检查：编号在已保存来源范围内，内容支持关系尚未验证。')
        if msg.role == "assistant" and msg.sources:
            try:
                srcs = json.loads(msg.sources)
                if isinstance(srcs, list) and srcs:
                    export_lines.append("\nSources:")
                    for index, src in enumerate(srcs, 1):
                        if not isinstance(src, dict):
                            continue
                        name = str(src.get("document_name") or "unknown").replace("\n", " ").strip()[:180]
                        location = []
                        if isinstance(src.get("page_number"), int) and src["page_number"] > 0:
                            location.append(f"page {src['page_number']}")
                        sheet = src.get("sheet_name")
                        start, end = src.get("row_start"), src.get("row_end")
                        if isinstance(sheet, str) and sheet and isinstance(start, int) and start > 0 and isinstance(end, int) and end >= start:
                            location.append(f"sheet {sheet.replace(chr(10), ' ')[:80]}, rows {start}-{end}")
                        suffix = f" ({'; '.join(location)})" if location else ""
                        export_lines.append(f"  - [{index}] {name}{suffix}")
                        content = src.get('content')
                        if isinstance(content, str) and content:
                            excerpt = content[:4000]
                            # A source can contain Markdown fences. Select a
                            # longer one so its contents remain literal data.
                            fence = '`' * max(3, max((len(m.group()) for m in re.finditer(r'`+',excerpt)),default=0) + 1)
                            export_lines.extend(['',fence+'text',excerpt,fence])
                            if len(content) > 4000 or src.get('content_truncated'):
                                export_lines.append('原文片段已截断；请回查完整文档。')
            except (json.JSONDecodeError, TypeError):
                pass
        export_lines.append("")

    export_text = "\n".join(export_lines)
    return {
        "conversation_id": conv_id,
        "title": conv.title,
        "export_text": export_text,
    }
