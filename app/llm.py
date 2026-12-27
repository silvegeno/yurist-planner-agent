"""Клиент OpenRouter; транспорт urllib учитывает окружение."""
import json
import socket
import time
from urllib import request, error
from . import config

class LLMError(Exception):
    def __init__(self, category, detail):
        self.category, self.detail = category, str(detail)
        super().__init__(f'{category}: {detail}')

class LLMClient:
    def chat(self, messages, tools):
        body = {'model': config.OPENROUTER_MODEL, 'messages': messages, 'max_tokens': 1200, 'temperature': 0.2}
        if tools:
            body.update(tools=tools, tool_choice='auto')
        req = request.Request(config.OPENROUTER_BASE_URL.rstrip('/') + '/chat/completions', data=json.dumps(body).encode(), headers={'Authorization': 'Bearer ' + config.OPENROUTER_API_KEY, 'Content-Type': 'application/json'})
        for attempt in range(3):
            try:
                with request.urlopen(req, timeout=60) as response:
                    data = json.loads(response.read().decode('utf-8'))
                choice = data['choices'][0]
                usage = data.get('usage') or {}
                return {'message': choice['message'], 'finish_reason': choice.get('finish_reason'), 'usage': {k: usage.get(k, 0) or 0 for k in ('prompt_tokens', 'completion_tokens', 'total_tokens', 'cost')}}
            except error.HTTPError as exc:
                category = 'http_5xx' if exc.code >= 500 else 'http_4xx'
                failure = LLMError(category, str(exc.code))
                if category == 'http_4xx':
                    raise failure from exc
            except (TimeoutError, socket.timeout) as exc:
                failure = LLMError('timeout', str(exc))
            except error.URLError as exc:
                failure = LLMError('timeout' if isinstance(exc.reason, (TimeoutError, socket.timeout)) else 'network', str(exc.reason))
            except (OSError,) as exc:
                failure = LLMError('network', str(exc))
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise LLMError('parse', str(exc)) from exc
            if attempt == 2:
                raise failure

def check_model(client=None):
    started = time.monotonic()
    try:
        result = (client or LLMClient()).chat([{'role': 'user', 'content': 'Вызови тестовый инструмент.'}], [{'type': 'function', 'function': {'name': 'test', 'description': 'Тест', 'parameters': {'type': 'object', 'properties': {}, 'additionalProperties': False}}}])
        ok = bool(result['message'].get('tool_calls')) or result.get('finish_reason') == 'tool_calls'
        detail = 'Модель доступна' if ok else 'Модель не вызвала инструмент'
    except Exception as exc:
        ok, detail = False, str(exc)
    return {'ok': ok, 'model': config.OPENROUTER_MODEL, 'latency_ms': round((time.monotonic() - started) * 1000), 'detail': detail}
