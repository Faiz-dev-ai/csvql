"""Local-only Ollama adapter using Python's standard library."""
import json
import os
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from csvql.errors import CsvqlError
from csvql.nl.intent import IntentReview, REVIEW_PROMPT, REVIEW_SCHEMA, parse_review
from csvql.nl.schema import Schema
from csvql.nl.translator import GRAMMAR, Translation, parse_translation, prompt_data


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise CsvqlError('Ollama redirects are not allowed')


def local_endpoint(value: str) -> str:
    parsed = urlsplit(value)
    if (parsed.scheme != 'http' or parsed.hostname not in {'localhost', '127.0.0.1', '::1'}
            or parsed.username or parsed.password or parsed.path not in {'', '/'}
            or parsed.query or parsed.fragment):
        raise ValueError('Ollama endpoint must be an HTTP loopback address without credentials or a path')
    return value.rstrip('/')


def request_json(endpoint: str, route: str, payload: dict | None, timeout: float) -> dict:
    opener = build_opener(ProxyHandler({}), NoRedirect())
    request = Request(local_endpoint(endpoint) + route,
                      data=None if payload is None else json.dumps(payload).encode(),
                      headers={'Content-Type': 'application/json'})
    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(128 * 1024 + 1)
        if len(raw) > 128 * 1024:
            raise CsvqlError('Ollama response exceeds 128 KiB')
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError('expected object')
        return result
    except HTTPError as exc:
        if exc.code == 404:
            raise CsvqlError('Ollama model is missing; install or configure an available local model') from exc
        raise CsvqlError(f'Ollama returned HTTP {exc.code}') from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise CsvqlError('Ollama is unavailable or timed out; start ollama serve and check the model') from exc
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise CsvqlError('Ollama returned invalid JSON') from exc


class OllamaTranslator:
    def __init__(self, model: str | None = None, endpoint: str | None = None, timeout: float = 60):
        self.model = model or os.environ.get('CSVQL_MODEL', 'qwen3:4b')
        self.endpoint = local_endpoint(endpoint or os.environ.get('CSVQL_OLLAMA_URL', 'http://127.0.0.1:11434'))
        if not 0 < timeout <= 120:
            raise ValueError('Ollama timeout must be between 0 and 120 seconds')
        self.timeout = timeout

    def available(self) -> dict:
        try:
            data = request_json(self.endpoint, '/api/tags', None, 2)
            names = [item['name'] for item in data.get('models', [])]
            return {'available': self.model in names, 'model': self.model, 'models': names}
        except (CsvqlError, KeyError, TypeError):
            return {'available': False, 'model': self.model, 'models': []}

    def translate(self, question: str, schema: Schema, *, feedback: str = '') -> Translation:
        output_schema = {'type': 'object', 'properties': {
            'status': {'type': 'string', 'enum': ['sql', 'unsupported', 'clarification']},
            'sql': {'type': 'string'}, 'message': {'type': 'string'}},
            'required': ['status', 'sql', 'message'], 'additionalProperties': False}
        content = self._chat(GRAMMAR,
                             'Translate the question in this data object. Return the translation object, not the input.\n'
                             + prompt_data(question, schema, feedback), output_schema)
        return parse_translation(content)

    def review_intent(self, question: str, schema: Schema, sql: str) -> IntentReview:
        data = {'question': question, 'dataset_id': schema.dataset_id, 'columns': schema.names,
                'candidate_sql': sql}
        return parse_review(self._chat(REVIEW_PROMPT, json.dumps(data, ensure_ascii=True), REVIEW_SCHEMA))

    def _chat(self, instructions: str, data: str, output_schema: dict) -> str:
        payload = {'model': self.model, 'stream': False, 'think': False, 'format': output_schema,
                   'keep_alive': '5m',
                   'options': {'temperature': 0, 'seed': 0, 'num_predict': 512, 'num_ctx': 8192},
                   'messages': [{'role': 'system', 'content': instructions},
                                {'role': 'user', 'content': data}]}
        try:
            # A process deadline also bounds a server that trickles response bytes.
            process = subprocess.run([sys.executable, '-m', 'csvql.nl.ollama'],
                                     input=json.dumps({'endpoint': self.endpoint, 'payload': payload,
                                                       'timeout': self.timeout}),
                                     capture_output=True, text=True, timeout=self.timeout)
        except subprocess.TimeoutExpired as exc:
            raise CsvqlError('Ollama translation deadline exceeded') from exc
        try:
            data = json.loads(process.stdout)
            if 'error' in data:
                raise CsvqlError(data['error'])
            if not data.get('done') or data.get('done_reason') == 'length':
                raise CsvqlError('Ollama output was incomplete; simplify the question')
            content = data['message']['content']
            if not isinstance(content, str):
                raise ValueError('expected message text')
            return content
        except (ValueError, KeyError, TypeError, RecursionError) as exc:
            raise CsvqlError('Ollama returned an invalid translation response') from exc


if __name__ == '__main__':
    try:
        request = json.loads(sys.stdin.read(256 * 1024))
        result = request_json(request['endpoint'], '/api/chat', request['payload'], request['timeout'])
    except CsvqlError as exc:
        result = {'error': str(exc)}
    print(json.dumps(result))
