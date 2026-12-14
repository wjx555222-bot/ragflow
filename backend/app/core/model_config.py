"""Validate model configuration without network calls or exposing credentials."""
from urllib.parse import urlsplit
import httpx
from openai import APIConnectionError, APITimeoutError, APIStatusError, AuthenticationError, PermissionDeniedError, RateLimitError, NotFoundError


class ModelConfigurationError(ValueError):
    pass


class ModelResponseError(RuntimeError):
    pass


def provider_status_message(status_code: int) -> str:
    """Give actionable HTTP diagnostics without returning provider-controlled bodies."""
    if status_code == 400 or status_code == 422:
        return '模型服务不接受当前请求，请检查接口类型、模型 ID 和请求参数。'
    if status_code == 401:
        return 'API 密钥无效或已过期，请检查此连接保存的密钥。'
    if status_code == 402:
        return '模型服务账户可能欠费或额度不足，请检查服务商账单与额度。'
    if status_code == 403:
        return '密钥没有访问此模型的权限，请检查服务商账号、项目和模型授权。'
    if status_code == 404:
        return '模型或 API 路径不存在，请检查模型 ID、接口类型和 API 根地址。'
    if status_code == 408 or status_code == 504:
        return '模型服务响应超时，请稍后重试。'
    if status_code == 429:
        return '模型服务限流或额度不足，请检查额度并稍后重试。'
    if status_code >= 500:
        return '模型服务暂时不可用，请稍后重试或查看服务商状态。'
    return '模型服务拒绝请求，请检查接口类型、地址和服务商配置。'


def require_complete_response(reason: str | None, allow_tools: bool = False) -> None:
    if reason == 'stop' or (allow_tools and reason == 'tool_calls'):
        return
    if reason == 'length':
        raise ModelResponseError('模型输出达到长度限制，回答未完成；请缩短请求或调整输出长度。')
    if reason == 'content_filter':
        raise ModelResponseError('模型服务中止了本次回答，回答未完成。')
    raise ModelResponseError('模型连接提前结束或缺少完成标记，回答未完成，请重试。')


def validate_model_config(api_key: str, base_url: str, model: str) -> None:
    key = (api_key or '').strip()
    markers = ('placeholder', 'your-api', 'your_api', 'your-deepseek', 'your-key', 'your_key', 'change-me', 'changeme')
    if not key or any(marker in key.lower() for marker in markers):
        raise ModelConfigurationError('模型服务未配置有效密钥，请在本地配置所选服务商的 API 密钥。')
    if key != api_key or any(char.isspace() for char in key):
        raise ModelConfigurationError('模型密钥包含空白字符，请检查本地配置。')
    try:
        url = urlsplit(base_url)
        valid = (url.scheme in ('http', 'https') and url.hostname and url.port != 0
                 and not url.username and not url.password and not url.query and not url.fragment
                 and not any(char.isspace() for char in base_url) and '\\' not in base_url)
    except (ValueError, TypeError):
        valid = False
    if not valid:
        raise ModelConfigurationError('模型服务地址无效，请填写完整的 HTTP 或 HTTPS 地址，不要在地址中包含密钥。')
    if not isinstance(model, str) or not model.strip() or model != model.strip():
        raise ModelConfigurationError('模型名称为空或包含首尾空白，请检查模型配置。')


def model_error_message(exc: Exception) -> str:
    if isinstance(exc, (ModelConfigurationError, ModelResponseError)):
        return str(exc)
    if isinstance(exc, (APITimeoutError, TimeoutError, httpx.TimeoutException)):
        return '模型服务响应超时，请稍后重试。'
    if isinstance(exc, (AuthenticationError, PermissionDeniedError)):
        return '模型服务认证或权限失败，请检查所选服务商的密钥和模型访问权限。'
    if isinstance(exc, RateLimitError):
        return '模型服务限流或额度不足，请检查额度并稍后重试。'
    if isinstance(exc, NotFoundError):
        return '模型或服务地址不存在，请检查模型名称和服务地址。'
    if isinstance(exc, APIStatusError):
        return provider_status_message(exc.status_code)
    if isinstance(exc, httpx.HTTPStatusError):
        return provider_status_message(exc.response.status_code)
    if isinstance(exc, (APIConnectionError, httpx.RequestError)):
        return '无法连接模型服务，请检查服务地址和网络后重试。'
    return '模型调用失败，请检查模型服务配置后重试。'
