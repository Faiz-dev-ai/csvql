import json
import subprocess
import unittest
from unittest.mock import patch

from csvql.errors import CsvqlError
from csvql.nl.ollama import OllamaTranslator, local_endpoint
from csvql.nl.schema import Schema


class OllamaTests(unittest.TestCase):
    def test_local_only(self):
        for url in ('https://example.com', 'http://example.com', 'http://localhost@evil.com',
                    'http://127.0.0.1/path', 'http://localhost?remote=1'):
            with self.assertRaises(ValueError):
                local_endpoint(url)
        self.assertEqual(local_endpoint('http://127.0.0.1:11434/'), 'http://127.0.0.1:11434')

    def test_structured_output_and_settings(self):
        output = {'done': True, 'message': {'content': json.dumps({'status': 'sql', 'sql': 'SELECT * FROM t', 'message': ''})}}
        with patch('csvql.nl.ollama.subprocess.run', return_value=subprocess.CompletedProcess([], 0, json.dumps(output))) as run:
            result = OllamaTranslator().translate('rows', Schema('t', (), 0, 100))
            self.assertEqual(result.sql, 'SELECT * FROM t')
            payload = json.loads(run.call_args.kwargs['input'])['payload']
            self.assertEqual(payload['options']['temperature'], 0)
            self.assertFalse(payload['stream'])

    def test_timeout_and_incomplete_output(self):
        with patch('csvql.nl.ollama.subprocess.run', side_effect=subprocess.TimeoutExpired('worker', 1)):
            with self.assertRaisesRegex(CsvqlError, 'deadline'):
                OllamaTranslator().translate('rows', Schema('t', (), 0, 100))
        for output in ({'done': False}, {'error': 'Model missing'}, {'done': True, 'done_reason': 'length'}):
            with patch('csvql.nl.ollama.subprocess.run', return_value=subprocess.CompletedProcess([], 0, json.dumps(output))):
                with self.assertRaises(CsvqlError):
                    OllamaTranslator().translate('rows', Schema('t', (), 0, 100))

    def test_reviewer_rejects_invalid_and_duplicate_verdicts(self):
        for payload in ('{}', '[]', '{"status":"match","status":"mismatch"}',
                        '{"status":"match","reason":""}', '{"status":"yes","reason":"ok"}'):
            output = {'done': True, 'message': {'content': payload}}
            with patch('csvql.nl.ollama.subprocess.run',
                       return_value=subprocess.CompletedProcess([], 0, json.dumps(output))):
                with self.assertRaisesRegex(CsvqlError, 'invalid response'):
                    OllamaTranslator().review_intent('rowz', Schema('t', (), 0, 100), 'SELECT * FROM t')

    def test_one_failed_check_blocks_even_if_other_checks_match(self):
        content = json.dumps(dict(reason='City filter omitted', filters='mismatch',
                                  ordering='match', result_shape='match'))
        output = {'done': True, 'message': {'content': content}}
        with patch('csvql.nl.ollama.subprocess.run',
                   return_value=subprocess.CompletedProcess([], 0, json.dumps(output))):
            result = OllamaTranslator().review_intent('namez in pune', Schema('t', (), 0, 100),
                                                     'SELECT name FROM t')
        self.assertEqual(result.status, 'mismatch')
        self.assertEqual(result.reason, 'City filter omitted')
