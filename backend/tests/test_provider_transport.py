import asyncio
import os
import secrets
import unittest
from unittest.mock import patch
from tests.provider_fixture import provider
os.environ.setdefault('SECRET_KEY', secrets.token_urlsafe(48))


class ProviderTransportTests(unittest.TestCase):
    def test_stream_output_limit_stops_consumption_and_closes_before_return(self):
        from types import SimpleNamespace
        from app.services import rag_service as service
        async def run(overflow):
            consumed, events = [], []
            closed = False
            async def chunks(messages):
                nonlocal closed
                try:
                    for index, text in enumerate(('x'*service.MAX_ANSWER_CHARS, 'more' if overflow else '', 'never')):
                        consumed.append(index)
                        yield SimpleNamespace(content=text,response_metadata={'finish_reason':'stop'} if not overflow and index == 1 else {})
                        if not overflow and index == 1:
                            return
                finally:
                    closed = True
            with patch.object(service.settings,'deepseek_api_key','synthetic-key'), \
                 patch.object(service.settings,'deepseek_base_url','https://api.deepseek.com/v1'), \
                 patch.object(service,'ChatOpenAI',return_value=SimpleNamespace(astream=chunks)):
                if overflow:
                    with self.assertRaisesRegex(ValueError,'50000'):
                        async for event in service.stream_rag_response('system','fixture','question','context'):
                            events.append(event)
                else:
                    events = [event async for event in service.stream_rag_response('system','fixture','question','context')]
            self.assertTrue(closed)
            self.assertEqual(consumed,[0,1])
            self.assertEqual(sum(len(event['content']) for event in events if event['type']=='text'),service.MAX_ANSWER_CHARS)
            self.assertEqual(any(event['type']=='done' for event in events),not overflow)
        asyncio.run(run(True))
        asyncio.run(run(False))

    def exercise(self, mode):
        from app.core.config import settings
        from app.core.model_config import model_error_message
        with provider(mode) as (url, requests), patch.object(settings, 'model_timeout_seconds', 0.1 if mode == 'timeout' else 30):
            with patch.object(settings, 'deepseek_api_key', 'fixture-key'), patch.object(settings, 'deepseek_base_url', url):
                try:
                    result = asyncio.run(self.call())
                    return result, None, requests
                except Exception as exc:
                    return None, model_error_message(exc), requests

    def test_actual_http_client_receives_answer(self):
        result, error, requests = self.exercise('ok')
        self.assertIsNone(error)
        self.assertIn('中文验收回答', str(result))
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]['path'], '/v1/chat/completions')

    def test_provider_failures_are_not_retried_or_exposed(self):
        for status in ('401', '429', '404', '500'):
            with self.subTest(status=status):
                _, error, requests = self.exercise(status)
                self.assertIsNotNone(error)
                self.assertNotIn('private-key', error)
                self.assertEqual(len(requests), 1)

    def test_actual_http_timeout_is_bounded(self):
        _, error, requests = self.exercise('timeout')
        self.assertIsNotNone(error)
        self.assertIn('超时', error)
        self.assertEqual(len(requests), 1)

    def test_incomplete_answer_is_not_success(self):
        for mode in ('length', 'truncated'):
            with self.subTest(mode=mode):
                _, error, _ = self.exercise(mode)
                self.assertIsNotNone(error, 'Incomplete provider answer was incorrectly successful')

    async def call(self):
        from app.services.rag_service import stream_rag_response
        return [event async for event in stream_rag_response('test', 'fixture-model', 'test', '', [])]

