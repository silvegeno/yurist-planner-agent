import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from app.llm import LLMClient, LLMError, check_model
from fake_llm import FakeLLM, call

class Response:
    def __init__(self, value): self.value = value
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def read(self): return self.value

class LLMTests(unittest.TestCase):
    def test_parse_response(self):
        data = {'choices': [{'message': {'role': 'assistant', 'content': 'ok'}, 'finish_reason': 'stop'}], 'usage': {'total_tokens': 3}}
        with patch('app.llm.request.urlopen', return_value=Response(json.dumps(data).encode())) as transport:
            result = LLMClient().chat([], [])
        self.assertEqual(result['usage']['total_tokens'], 3); self.assertEqual(transport.call_args.kwargs['timeout'], 60)
    def test_parse_error(self):
        with patch('app.llm.request.urlopen', return_value=Response(b'bad')):
            with self.assertRaises(LLMError) as e: LLMClient().chat([], [])
        self.assertEqual(e.exception.category, 'parse')
    def test_http_4xx_no_retry(self):
        error = HTTPError('https://example.test', 401, 'no', {}, io.BytesIO())
        with patch('app.llm.request.urlopen', side_effect=error) as transport:
            with self.assertRaises(LLMError) as e: LLMClient().chat([], [])
        self.assertEqual(e.exception.category, 'http_4xx'); self.assertEqual(transport.call_count, 1)
    def test_5xx_retry(self):
        error = HTTPError('https://example.test', 503, 'no', {}, io.BytesIO())
        with patch('app.llm.request.urlopen', side_effect=error) as transport:
            with self.assertRaises(LLMError) as e: LLMClient().chat([], [])
        self.assertEqual(e.exception.category, 'http_5xx'); self.assertEqual(transport.call_count, 3)
    def test_network_retry(self):
        with patch('app.llm.request.urlopen', side_effect=URLError('offline')) as transport:
            with self.assertRaises(LLMError) as e: LLMClient().chat([], [])
        self.assertEqual(e.exception.category, 'network'); self.assertEqual(transport.call_count, 3)
    def test_timeout_retry(self):
        with patch('app.llm.request.urlopen', side_effect=TimeoutError()) as transport:
            with self.assertRaises(LLMError) as e: LLMClient().chat([], [])
        self.assertEqual(e.exception.category, 'timeout'); self.assertEqual(transport.call_count, 3)
    def test_check_model(self): self.assertTrue(check_model(FakeLLM([call('test', {})]))['ok'])
