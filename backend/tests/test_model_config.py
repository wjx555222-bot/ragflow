import unittest
import httpx
from openai import APIStatusError, AuthenticationError, RateLimitError, APITimeoutError, APIConnectionError, NotFoundError
from app.core.model_config import validate_model_config, model_error_message, ModelConfigurationError


class ModelConfigTests(unittest.TestCase):
    def test_placeholder_and_malformed_config_rejected_without_secret_echo(self):
        for key in ('', 'sk-placeholder', 'sk-your-deepseek-key', 'sk-your-api-key-here', ' key ', 'key\nvalue'):
            with self.subTest(key=key), self.assertRaises(ModelConfigurationError):
                validate_model_config(key, 'https://service.example/v1', 'model')
        for url in ('not-a-url', 'ftp://host/v1', 'https://host:bad/v1', 'https://host:0', 'https://user:secret@host/v1', 'https://host?api_key=secret', 'https://host/#fragment', 'https://ho st', ''):
            with self.subTest(url=url), self.assertRaises(ModelConfigurationError) as error:
                validate_model_config('test-valid-key', url, 'model')
            self.assertNotIn('secret', str(error.exception))
        validate_model_config('local-key', 'http://127.0.0.1:8080/v1', 'local-model')
        with self.assertRaises(ModelConfigurationError):
            validate_model_config('key', 'https://host/v1', ' ')

    def test_provider_errors_are_actionable_and_do_not_echo_remote_payloads(self):
        request = httpx.Request('POST', 'https://host/v1')
        for cls, status, expected in [(AuthenticationError,401,'认证'),(RateLimitError,429,'限流'),(NotFoundError,404,'不存在')]:
            exc = cls('secret remote response', response=httpx.Response(status, request=request), body={'api_key':'secret'})
            message = model_error_message(exc)
            self.assertIn(expected, message)
            self.assertNotIn('secret', message)
        self.assertIn('超时', model_error_message(APITimeoutError(request=request)))
        self.assertIn('超时', model_error_message(TimeoutError()))
        self.assertIn('无法连接', model_error_message(APIConnectionError(request=request)))
        self.assertNotIn('secret', model_error_message(RuntimeError('secret')))

    def test_payment_required_reports_account_problem_without_provider_body(self):
        request = httpx.Request('POST', 'https://host/v1/chat/completions')
        response = httpx.Response(402, request=request, json={'api_key': 'secret'})
        error = APIStatusError('secret remote response', response=response, body=response.json())
        for exc in (error, httpx.HTTPStatusError('secret', request=request, response=response)):
            message = model_error_message(exc)
            self.assertIn('欠费或额度不足', message)
            self.assertNotIn('secret', message)
