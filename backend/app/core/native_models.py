"""Text and client-tool adapters for Anthropic Messages and Gemini REST APIs.

HTTP clients are supplied by model_connections so native calls keep its network policy.
Credentials are excluded from model serialization and callback parameters.
"""
import json
import re
import uuid
from typing import Any

import httpx
from pydantic import Field, SecretStr
from langchain_core.language_models.chat_models import BaseChatModel, agenerate_from_stream
from langchain_core.messages import AIMessage, AIMessageChunk, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGenerationChunk
from langchain_core.utils.function_calling import convert_to_openai_tool
from app.core.model_config import ModelConfigurationError, ModelResponseError, provider_status_message


def native_headers(protocol, key):
    if protocol == 'anthropic':
        return {'x-api-key': key, 'anthropic-version': '2023-06-01'}
    return {'x-goog-api-key': key}


def model_id(value):
    value = value.removeprefix('models/')
    if not re.fullmatch(r'[A-Za-z0-9._-]+', value):
        raise ModelConfigurationError('Gemini 模型 ID 只能包含字母、数字、点、下划线和短横线。')
    return value


def check_status(response):
    code = response.status_code
    if code >= 400:
        raise ModelConfigurationError(f'{provider_status_message(code)}（HTTP {code}）')


async def bounded_json(response):
    check_status(response)
    content = bytearray()
    async for part in response.aiter_bytes():
        content.extend(part)
        if len(content) > 1024 * 1024:
            raise ModelResponseError('模型服务响应过大。')
    try:
        value = json.loads(content)
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except (ValueError, TypeError):
        raise ModelResponseError('模型服务响应格式无效。') from None


async def sse_events(response):
    """Bound memory even for a broken server sending an unterminated SSE line."""
    import codecs
    decoder = codecs.getincrementaldecoder('utf-8')()
    buffer, data, total = '', [], 0
    async for part in response.aiter_bytes():
        total += len(part)
        if total > 8 * 1024 * 1024:
            raise ModelResponseError('模型流式响应过大。')
        buffer += decoder.decode(part)
        if len(buffer) > 1024 * 1024:
            raise ModelResponseError('模型流式数据行过大。')
        while '\n' in buffer:
            line, buffer = buffer.split('\n', 1)
            line = line.rstrip('\r')
            if not line:
                if data:
                    try:
                        event = json.loads('\n'.join(data))
                        if not isinstance(event, dict):
                            raise ValueError()
                    except ValueError:
                        raise ModelResponseError('模型流式响应格式无效。') from None
                    data = []
                    yield event
            elif line.startswith('data:'):
                data.append(line[5:].lstrip(' '))
    if buffer.strip() or data:
        raise ModelResponseError('模型连接提前结束，回答未完成。')


def request_body(protocol, messages, model, temperature, max_tokens, tools):
    system, turns, call_names = [], [], {}
    for msg in messages:
        if isinstance(msg, SystemMessage):
            system.append(str(msg.content))
            continue
        if isinstance(msg, ToolMessage):
            role = 'user'
            if protocol == 'anthropic':
                parts = [{'type': 'tool_result', 'tool_use_id': msg.tool_call_id, 'content': str(msg.content), 'is_error': msg.status == 'error'}]
            else:
                name = msg.name or call_names.get(msg.tool_call_id)
                if not name:
                    raise ModelConfigurationError('工具结果缺少对应的工具名称。')
                response = {'name': name, 'response': {'result': str(msg.content)}}
                # IDs generated locally for older Gemini models must not be sent as native IDs.
                if not msg.tool_call_id.startswith('local_'):
                    response['id'] = msg.tool_call_id
                parts = [{'functionResponse': response}]
        else:
            assistant = isinstance(msg, AIMessage)
            role = ('assistant' if protocol == 'anthropic' else 'model') if assistant else 'user'
            calls = msg.tool_calls if assistant else []
            call_names.update({call['id']: call['name'] for call in calls})
            # Preserve signed Gemini parts across the tool roundtrip exactly as returned.
            preserved = msg.additional_kwargs.get('native_parts') if assistant else None
            if protocol == 'gemini' and preserved:
                parts = preserved
            else:
                if not isinstance(msg.content, str):
                    raise ModelConfigurationError('此原生连接当前仅支持文本消息和工具调用。')
                parts = ([{'type': 'text', 'text': msg.content}] if protocol == 'anthropic' else [{'text': msg.content}]) if msg.content else []
                for call in calls:
                    if protocol == 'anthropic':
                        parts.append({'type': 'tool_use', 'id': call['id'], 'name': call['name'], 'input': call['args']})
                    else:
                        parts.append({'functionCall': {'name': call['name'], 'args': call['args']}})
        key = 'content' if protocol == 'anthropic' else 'parts'
        if turns and turns[-1]['role'] == role:
            turns[-1][key].extend(parts)
        else:
            turns.append({'role': role, key: list(parts)})
    if protocol == 'anthropic':
        body = {'model': model, 'messages': turns, 'max_tokens': max_tokens, 'stream': True}
        # Claude temperature is bounded at 1; no reasoning options are enabled here.
        body['temperature'] = min(temperature, 1.0)
        if system:
            body['system'] = '\n\n'.join(system)
        if tools:
            body['tools'] = [{'name': t['name'], 'description': t.get('description', ''), 'input_schema': t['parameters']} for t in tools]
    else:
        body = {'contents': turns, 'generationConfig': {'temperature': temperature, 'maxOutputTokens': max_tokens}}
        if system:
            body['systemInstruction'] = {'parts': [{'text': '\n\n'.join(system)}]}
        if tools:
            body['tools'] = [{'functionDeclarations': [{'name': t['name'], 'description': t.get('description', ''), 'parametersJsonSchema': t['parameters']} for t in tools]}]
    return body


class NativeChatModel(BaseChatModel):
    protocol: str
    model: str
    base_url: str
    api_key: SecretStr = Field(exclude=True, repr=False)
    client: Any = Field(exclude=True, repr=False)
    temperature: float = 0.7
    max_tokens: int = 2048

    @property
    def _llm_type(self):
        return 'flow-native-' + self.protocol

    @property
    def _identifying_params(self):
        return {'protocol': self.protocol, 'model': self.model}

    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        if tool_choice not in (None, 'auto'):
            raise ModelConfigurationError('原生连接当前只支持自动工具选择。')
        return self.bind(tools=[convert_to_openai_tool(tool)['function'] for tool in tools], **kwargs)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        raise NotImplementedError('Native model calls require async execution')

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        return await agenerate_from_stream(self._astream(messages, stop=stop, run_manager=run_manager, **kwargs))

    async def _astream(self, messages, stop=None, run_manager=None, **kwargs):
        body = request_body(self.protocol, messages, self.model, self.temperature, self.max_tokens, kwargs.get('tools', []))
        if stop:
            if self.protocol == 'anthropic': body['stop_sequences'] = stop
            else: body['generationConfig']['stopSequences'] = stop
        path = '/messages' if self.protocol == 'anthropic' else f'/models/{model_id(self.model)}:streamGenerateContent?alt=sse'
        reason, ended, calls, blocks, native_parts = None, False, [], {}, []
        try:
            async with self.client.stream('POST', self.base_url.rstrip('/') + path,
                    headers=native_headers(self.protocol, self.api_key.get_secret_value()), json=body) as response:
                check_status(response)
                async for event in sse_events(response):
                    if event.get('error') or event.get('type') == 'error':
                        raise ModelResponseError('模型服务中止了本次回答，请稍后重试。')
                    texts = []
                    if self.protocol == 'anthropic':
                        kind = event.get('type')
                        if kind == 'content_block_start':
                            block = event['content_block']
                            if block.get('type') == 'tool_use':
                                blocks[event['index']] = {'id': block['id'], 'name': block['name'], 'args': '', 'initial': block.get('input', {})}
                            elif block.get('type') == 'text' and block.get('text'):
                                texts.append(block['text'])
                        elif kind == 'content_block_delta':
                            delta = event['delta']
                            if delta.get('type') == 'text_delta': texts.append(delta['text'])
                            elif delta.get('type') == 'input_json_delta': blocks[event['index']]['args'] += delta['partial_json']
                        elif kind == 'message_delta': reason = event.get('delta', {}).get('stop_reason') or reason
                        elif kind == 'message_stop': ended = True
                    else:
                        if event.get('promptFeedback', {}).get('blockReason'):
                            raise ModelResponseError('模型服务拦截了本次请求。')
                        for candidate in event.get('candidates', []):
                            if candidate.get('index', 0) != 0: continue
                            parts = candidate.get('content', {}).get('parts', [])
                            native_parts.extend(parts)
                            for part in parts:
                                if part.get('text') and not part.get('thought'): texts.append(part['text'])
                                if 'functionCall' in part:
                                    call = part['functionCall']
                                    calls.append({'id': call.get('id') or 'local_' + uuid.uuid4().hex, 'name': call['name'], 'args': call.get('args', {})})
                            if candidate.get('finishReason'):
                                reason, ended = candidate['finishReason'], True
                    for value in texts:
                        yield ChatGenerationChunk(message=AIMessageChunk(content=value))
        except httpx.TimeoutException:
            raise ModelResponseError('模型服务响应超时，请稍后重试。') from None
        except httpx.HTTPError:
            raise ModelResponseError('无法连接模型服务，请检查地址和网络。') from None
        if not ended or reason is None:
            raise ModelResponseError('模型连接提前结束或缺少完成标记，回答未完成。')
        if self.protocol == 'anthropic':
            for block in blocks.values():
                try:
                    args = json.loads(block['args']) if block['args'] else block['initial']
                except ValueError:
                    raise ModelResponseError('模型返回的工具参数不完整。') from None
                calls.append({'id': block['id'], 'name': block['name'], 'args': args})
            finish = {'end_turn': 'stop', 'stop_sequence': 'stop', 'max_tokens': 'length', 'tool_use': 'tool_calls'}.get(reason, 'content_filter')
        else:
            finish = 'tool_calls' if reason == 'STOP' and calls else {'STOP': 'stop', 'MAX_TOKENS': 'length'}.get(reason, 'content_filter')
        if (finish == 'tool_calls') != bool(calls):
            raise ModelResponseError('模型工具调用的完成状态不一致。')
        if any(not isinstance(call['args'], dict) for call in calls):
            raise ModelResponseError('模型返回的工具参数格式无效。')
        chunks = [{'index': i, 'id': call['id'], 'name': call['name'], 'args': json.dumps(call['args'])} for i, call in enumerate(calls)]
        yield ChatGenerationChunk(message=AIMessageChunk(content='', tool_call_chunks=chunks,
            additional_kwargs={'native_parts': native_parts} if self.protocol == 'gemini' and calls else {},
            response_metadata={'finish_reason': finish}))


def make_native_model(connection, client_options, temperature=0.7, max_tokens=2048):
    return NativeChatModel(protocol=connection['protocol'], model=connection['model'],
        base_url=connection['base_url'], api_key=connection['api_key'],
        client=client_options['http_async_client'], temperature=temperature, max_tokens=max_tokens)
