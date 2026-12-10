"""HTTP contract tests, enabled with the nl and test extras."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

from csvql.nl.service import Limits
from csvql.nl.translator import FakeTranslator, Translation

HAS_WEB = all(importlib.util.find_spec(name) for name in ('fastapi', 'httpx'))


@unittest.skipUnless(HAS_WEB, 'Install CSVQL with the nl and test extras')
class WebTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from csvql.web.api import create_app

        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.create_app = create_app
        self.translator = FakeTranslator({'Count employees': Translation('sql', 'SELECT COUNT(*) FROM employees')})
        self.client = TestClient(create_app(self.root, self.translator, Limits(max_input_bytes=1024)),
                                 base_url="http://localhost")

    def upload(self, content, name='data.csv'):
        return self.client.post('/datasets/upload', content=content,
                                headers={'content-type': 'text/csv', 'x-filename': name})

    def test_demo_health_and_queries(self):
        self.assertEqual(self.client.get('/health').json()['status'], 'ok')
        self.assertEqual(self.client.get('/datasets').json()['datasets'][0]['dataset_id'], 'employees')
        self.assertEqual(self.client.get('/openapi.json').status_code, 200)
        result = self.client.post('/ask', json={'dataset_id': 'employees', 'question': 'Count employees'})
        self.assertEqual(result.json()['rows'], [{'COUNT(*)': 8}])
        response = self.client.post('/query', json={'dataset_id': 'employees', 'sql': 'SELECT name FROM employees LIMIT 1'})
        self.assertEqual(response.json()['rows'], [{'name': 'Arjun'}])
        bad = self.client.post('/query', json={'dataset_id': 'employees', 'sql': 'SELECT * FROM other'})
        self.assertEqual(bad.status_code, 422)

    def test_upload_and_reload(self):
        first = self.upload('name,value\nAda,5\n')
        second = self.upload('name,value\nAda,6\n')
        self.assertEqual(first.status_code, 201)
        dataset_id = first.json()['dataset_id']
        self.assertNotEqual(dataset_id, second.json()['dataset_id'])
        from fastapi.testclient import TestClient
        restarted = TestClient(self.create_app(self.root, self.translator), base_url="http://localhost")
        result = restarted.post('/query', json={'dataset_id': dataset_id,
                                               'sql': f'SELECT value FROM {dataset_id}'})
        self.assertEqual(result.json()['rows'], [{'value': '5'}])

    def test_bad_uploads_leave_no_files(self):
        for content, name in (('a\n1', '../data.csv'), ('a,a\n1,2', 'data.csv'),
                              ('a\n' + '1\n' * 101 + '1,2', 'data.csv'), (b'a\n\xff', 'data.csv')):
            with self.subTest(name=name):
                self.assertEqual(self.upload(content, name).status_code, 422)
        self.assertEqual(self.upload(b'a' * 1025).status_code, 413)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_origin_and_request_limits(self):
        self.assertEqual(self.client.post('/query', json={}, headers={'origin': 'https://example.org'}).status_code, 403)
        self.assertEqual(self.client.post('/query', content='{}').status_code, 415)
        self.assertEqual(self.client.post('/query', json={'sql': 'x' * 200000}).status_code, 413)
