"""Owner-scoped saved model connections. Never serialize decrypted credentials."""
import asyncio
import base64
import hashlib
import ipaddress
import socket
import uuid
from typing import Literal
from contextlib import asynccontextmanager

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import String, Text, Boolean, select
from sqlalchemy.orm import Mapped, mapped_column

from app.core.auth import get_current_user
from app.core.config import settings
from app.core.database import Base, get_db
from app.core.model_config import validate_model_config, ModelConfigurationError, ModelResponseError, model_error_message, provider_status_message

PROJECT = "ragflow"
RESOURCE_SCOPE = "conversation"


class ModelConnection(Base):
    __tablename__ = "model_connections"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(100))
    provider: Mapped[str] = mapped_column(String(100))
    protocol: Mapped[str] = mapped_column(String(20), default="openai", server_default="openai")
    base_url: Mapped[str] = mapped_column(String(1000))
    model: Mapped[str] = mapped_column(String(200))
    encrypted_key: Mapped[str] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class ModelSelection(Base):
    __tablename__ = "model_selections"
    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    scope: Mapped[str] = mapped_column(String(30), primary_key=True)
    resource_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    # Keep deleted IDs: a missing selected connection must never use a different key.
    connection_id: Mapped[str] = mapped_column(String(36))


def cipher():
    material = settings.model_connection_encryption_key or settings.secret_key
    key = hashlib.sha256((PROJECT + ':model-connections:v1:' + material).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def decrypt(row):
    try:
        return cipher().decrypt(row.encrypted_key.encode()).decode()
    except InvalidToken:
        raise ModelConfigurationError("密钥无法解密，请恢复加密配置或重新填写该连接的密钥。") from None


def public_view(row):
    return {key: getattr(row, key) for key in ('id', 'name', 'provider', 'protocol', 'base_url', 'model', 'is_active')} | {'key_mask': '••••••••'}


def origin(url):
    return (url.scheme, url.host, url.port)


async def pinned_target(value):
    url = httpx.URL(value)
    allowed = {origin(httpx.URL(item.strip())) for item in settings.model_connection_allowed_origins.split(',') if item.strip()}
    trusted = origin(url) in allowed
    if not trusted and (url.scheme != 'https' or url.port not in (None, 443)):
        raise ModelConfigurationError("公网连接必须使用 HTTPS 默认端口；本地服务需管理员配置允许的地址。")
    try:
        addresses = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(
            url.host, url.port or (443 if url.scheme == 'https' else 80), type=socket.SOCK_STREAM), 5)
    except (OSError, TimeoutError):
        raise ModelConfigurationError("无法解析模型服务地址。") from None
    ips = sorted({item[4][0] for item in addresses})
    if not ips or (not trusted and any(not ipaddress.ip_address(ip).is_global or ipaddress.ip_address(ip).is_multicast for ip in ips)):
        raise ModelConfigurationError("此模型地址指向非公网网络，需管理员明确允许。")
    return url.copy_with(host=ips[0])


class ConnectionTransport(httpx.AsyncBaseTransport):
    def __init__(self, base_url):
        self.base = httpx.URL(base_url)
        self.transport = httpx.AsyncHTTPTransport(retries=0)

    async def handle_async_request(self, request):
        if origin(request.url) != origin(self.base):
            raise ModelConfigurationError("模型请求不能跳转到其他服务。")
        pinned = await pinned_target(str(request.url))
        headers = request.headers.copy()
        headers['host'] = request.url.netloc.decode()
        extensions = dict(request.extensions, sni_hostname=request.url.host)
        forwarded = httpx.Request(request.method, pinned, headers=headers, stream=request.stream, extensions=extensions)
        response = await self.transport.handle_async_request(forwarded)
        if 300 <= response.status_code < 400:
            await response.aclose()
            raise ModelConfigurationError("模型服务返回了跳转，请填写最终 API 地址。")
        return response

    async def aclose(self):
        await self.transport.aclose()


@asynccontextmanager
async def connection_client(connection):
    if connection is None:
        yield {}
        return
    async with httpx.AsyncClient(transport=ConnectionTransport(connection['base_url']),
            trust_env=False, follow_redirects=False, timeout=settings.model_timeout_seconds) as client:
        yield {'http_async_client': client}


async def owned(db, user_id, connection_id):
    row = await db.scalar(select(ModelConnection).where(ModelConnection.id == connection_id, ModelConnection.user_id == user_id))
    if row is None:
        raise HTTPException(404, "模型连接不存在")
    return row


async def resolve_connection(db, user_id, scope='default', resource_id='me', explicit_id=None):
    selected = explicit_id
    if not selected:
        binding = await db.get(ModelSelection, (user_id, scope, resource_id))
        if binding is None and scope != 'default':
            binding = await db.get(ModelSelection, (user_id, 'default', 'me'))
        selected = binding.connection_id if binding else None
    if not selected:
        return None
    row = await db.scalar(select(ModelConnection).where(ModelConnection.id == selected, ModelConnection.user_id == user_id))
    if row is None or not row.is_active:
        raise ModelConfigurationError("选中的模型连接已删除、停用或无权使用，请重新选择。")
    return {'base_url': row.base_url, 'api_key': decrypt(row), 'model': row.model, 'protocol': row.protocol}


class ConnectionInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    provider: str = Field(default='自定义', min_length=1, max_length=100)
    protocol: Literal['openai', 'anthropic', 'gemini'] = 'openai'
    base_url: str = Field(min_length=1, max_length=1000)
    model: str = Field(min_length=1, max_length=200)
    api_key: SecretStr | None = Field(default=None, max_length=4096)
    is_active: bool = True


class SelectionInput(BaseModel):
    connection_id: str | None = Field(default=None, max_length=36)


router = APIRouter(prefix='/api/model-connections', tags=['model-connections'])


@router.get('')
async def list_connections(db=Depends(get_db), user=Depends(get_current_user)):
    rows = (await db.scalars(select(ModelConnection).where(ModelConnection.user_id == user.id).order_by(ModelConnection.name, ModelConnection.id))).all()
    return [public_view(row) for row in rows]


async def validate_input(data, existing=None):
    key = data.api_key.get_secret_value() if data.api_key and data.api_key.get_secret_value() else None
    if key is None and existing is None:
        raise HTTPException(422, '请填写 API 密钥')
    try:
        validate_model_config(key or "stored-connection-key", data.base_url, data.model)
        if not data.name.strip() or not data.provider.strip():
            raise ModelConfigurationError('连接名称和服务商不能为空')
        if existing is None or existing.base_url != data.base_url.rstrip("/"):
            await pinned_target(data.base_url)
    except ModelConfigurationError as exc:
        raise HTTPException(422, str(exc)) from None
    values = data.model_dump(exclude={'api_key'})
    if existing and 'protocol' not in data.model_fields_set:
        values['protocol'] = existing.protocol
    if existing and key is None and (
        values['protocol'] != existing.protocol
        or values['base_url'].rstrip('/') != existing.base_url.rstrip('/')
    ):
        raise HTTPException(422, '切换接口类型或服务地址时请填写对应服务商的密钥。')
    if values['protocol'] == 'gemini':
        from app.core.native_models import model_id
        try:
            model_id(values['model'])
        except ModelConfigurationError as exc:
            raise HTTPException(422, str(exc)) from None
    values = {k: v.strip() if isinstance(v, str) else v for k, v in values.items()}
    values['base_url'] = values['base_url'].rstrip('/')
    if key is not None:
        values['encrypted_key'] = cipher().encrypt(key.encode()).decode()
    return values


@router.post('', status_code=201)
async def create_connection(data: ConnectionInput, db=Depends(get_db), user=Depends(get_current_user)):
    row = ModelConnection(user_id=user.id, **await validate_input(data))
    db.add(row)
    await db.commit()
    return public_view(row)


@router.put('/{connection_id}')
async def edit_connection(connection_id: str, data: ConnectionInput, db=Depends(get_db), user=Depends(get_current_user)):
    row = await owned(db, user.id, connection_id)
    for key, value in (await validate_input(data, row)).items():
        setattr(row, key, value)
    await db.commit()
    return public_view(row)


@router.delete('/{connection_id}', status_code=204)
async def delete_connection(connection_id: str, db=Depends(get_db), user=Depends(get_current_user)):
    await db.delete(await owned(db, user.id, connection_id))
    await db.commit()


async def check_resource(db, user_id, scope, resource_id):
    if scope == 'default' and resource_id == 'me':
        return
    if scope != RESOURCE_SCOPE:
        raise HTTPException(404, '对象不存在')
    if scope == 'agent':
        from app.models.agent import Agent as Resource
    elif scope == 'conversation':
        from app.models.conversation import Conversation as Resource
    else:
        raise HTTPException(404, '对象不存在')
    if not await db.scalar(select(Resource.id).where(Resource.id == resource_id, Resource.user_id == user_id)):
        raise HTTPException(404, '对象不存在')


@router.get('/selection/{scope}/{resource_id}')
async def get_selection(scope: str, resource_id: str, db=Depends(get_db), user=Depends(get_current_user)):
    await check_resource(db, user.id, scope, resource_id)
    row = await db.get(ModelSelection, (user.id, scope, resource_id))
    return {'connection_id': row.connection_id if row else None}


@router.put('/selection/{scope}/{resource_id}')
async def set_selection(scope: str, resource_id: str, data: SelectionInput, db=Depends(get_db), user=Depends(get_current_user)):
    await check_resource(db, user.id, scope, resource_id)
    if data.connection_id:
        connection = await owned(db, user.id, data.connection_id)
        if not connection.is_active:
            raise HTTPException(422, '不能选择停用的连接')
    row = await db.get(ModelSelection, (user.id, scope, resource_id))
    if data.connection_id:
        if row:
            row.connection_id = data.connection_id
        else:
            db.add(ModelSelection(user_id=user.id, scope=scope, resource_id=resource_id, connection_id=data.connection_id))
    elif row:
        await db.delete(row)
    await db.commit()
    return {'connection_id': data.connection_id or None}


async def probe(connection_id, db, user, models=False):
    row = await owned(db, user.id, connection_id)
    if not row.is_active:
        raise HTTPException(422, '请先启用连接')
    try:
        connection = {'base_url': row.base_url, 'api_key': decrypt(row), 'model': row.model, 'protocol': row.protocol}
        async with asyncio.timeout(settings.model_timeout_seconds):
            async with connection_client(connection) as options:
                client = options['http_async_client']
                if row.protocol != 'openai':
                    from app.core.native_models import make_native_model, native_headers, bounded_json
                    if models:
                        async with client.stream('GET', row.base_url + '/models', headers=native_headers(row.protocol, connection['api_key'])) as response:
                            result = await bounded_json(response)
                        if row.protocol == 'gemini':
                            names = [item['name'].removeprefix('models/') for item in result.get('models', []) if isinstance(item.get('name'), str) and 'generateContent' in item.get('supportedGenerationMethods', [])]
                        else:
                            names = [item['id'] for item in result.get('data', []) if isinstance(item.get('id'), str)]
                        return {'models': names[:500]}
                    reply = await make_native_model(connection, options, max_tokens=32).ainvoke('Reply OK.')
                    if reply.response_metadata.get('finish_reason') not in ('stop', 'length'):
                        raise ModelConfigurationError('模型服务未正常完成连接测试。')
                    return {'ok': True, 'message': '连接测试成功'}
                suffix = '/models' if models else '/chat/completions'
                payload = None if models else {'model': row.model, 'messages': [{'role': 'user', 'content': 'Reply OK.'}], 'max_tokens': 64}
                if payload is not None and httpx.URL(row.base_url).host == 'api.deepseek.com':
                    payload['thinking'] = {'type': 'disabled'}
                async with client.stream('GET' if models else 'POST', row.base_url + suffix,
                        headers={'Authorization': 'Bearer ' + connection['api_key']}, json=payload) as response:
                    if response.status_code >= 400:
                        raise ModelConfigurationError(f'{provider_status_message(response.status_code)}（HTTP {response.status_code}）')
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > 1024 * 1024:
                            raise ModelConfigurationError('模型服务响应过大')
                import json
                try:
                    result = json.loads(body)
                except (ValueError, TypeError):
                    raise ModelResponseError('模型服务返回内容无效，请检查接口类型和 API 根地址。') from None
                if not isinstance(result, dict):
                    raise ModelResponseError('模型服务返回内容无效，请检查接口类型和 API 根地址。')
                if models:
                    return {'models': [item['id'] for item in result.get('data', []) if isinstance(item, dict) and isinstance(item.get('id'), str)][:500]}
                choices = result.get('choices')
                if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict) or not isinstance(choices[0].get('message'), dict) or choices[0].get('finish_reason') not in ('stop', 'length') or not isinstance(choices[0]['message'].get('content'), str) or not choices[0]['message']['content'].strip():
                    raise ModelConfigurationError('响应格式不是兼容的聊天接口')
                return {'ok': True, 'message': '连接测试成功'}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, model_error_message(exc)) from None


@router.post('/{connection_id}/test')
async def test_connection(connection_id: str, db=Depends(get_db), user=Depends(get_current_user)):
    return await probe(connection_id, db, user)


@router.get('/{connection_id}/models')
async def list_models(connection_id: str, db=Depends(get_db), user=Depends(get_current_user)):
    return await probe(connection_id, db, user, models=True)
