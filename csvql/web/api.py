"""Local HTTP API for the optional CSVQL workspace."""
from dataclasses import asdict
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import unquote
from uuid import uuid4

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from csvql.errors import CsvqlError
from csvql.nl.ollama import OllamaTranslator
from csvql.nl.schema import extract_schema
from csvql.nl.service import Limits, QueryService

UPLOAD_ID = re.compile(r'csv_[a-z0-9_]{1,32}_[0-9a-f]{32}')


class DatasetRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    dataset_id: str = Field(min_length=1, max_length=80)


class AskRequest(DatasetRequest):
    question: str = Field(min_length=1, max_length=4000)


class SQLRequest(DatasetRequest):
    sql: str = Field(min_length=1, max_length=16000)


class ErrorInfo(BaseModel):
    code: str
    message: str


class QueryResponse(BaseModel):
    status: str
    dataset_id: str
    question: str | None
    sql: str
    validation_status: str
    intent_status: str
    columns: list[str]
    rows: list[dict[str, str | int | None]]
    row_count: int
    truncated: bool
    retry_count: int
    timings: dict[str, float]
    error: ErrorInfo | None
    message: str | None = None
    overall_count: int | None = None
    overall_sql: str | None = None
    suggestion: str | None = None


def error(status, code, message):
    return JSONResponse({'status': 'error', 'error': {'code': code, 'message': message}}, status)


def query_response(result):
    if result['error'] is None:
        return result
    status = {
        'dataset_not_found': 404, 'validation_error': 422, 'request_error': 422,
        'execution_error': 422, 'intent_mismatch': 422, 'intent_unavailable': 503, 'busy': 429, 'translation_unavailable': 503,
        'execution_timeout': 504, 'service_error': 500,
    }.get(result['error']['code'], 500)
    return JSONResponse(result, status)


def create_app(storage: Path | None = None, translator=None, limits: Limits | None = None):
    root = Path(storage or os.environ.get('CSVQL_DATA_DIR', '.csvql-data')).resolve()
    limits = limits or Limits(max_input_bytes=int(os.environ.get('CSVQL_MAX_INPUT_BYTES', 10 * 1024 * 1024)))
    translator = translator if translator is not None else OllamaTranslator()
    service = QueryService({'employees': Path(__file__).with_name('employees.csv')}, translator, limits)
    schemas = {}
    for path in root.glob('*.csv'):
        if not path.is_symlink() and path.is_file() and UPLOAD_ID.fullmatch(path.stem):
            service.datasets[path.stem] = path
    for dataset_id, path in service.datasets.items():
        try:
            schemas[dataset_id] = asdict(extract_schema(path, dataset_id, max_bytes=limits.max_input_bytes, validate_all=True))
        except CsvqlError:
            continue
    service.datasets = {key: service.datasets[key] for key in schemas}
    app = FastAPI(title='CSVQL', version='2.0.0', max_body_size=limits.max_input_bytes)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['localhost', '127.0.0.1', '[::1]'])

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        fields = ', '.join('.'.join(map(str, item['loc'])) for item in exc.errors())
        return error(422, 'invalid_request', f'Check request fields: {fields}')

    @app.middleware('http')
    async def local_writes(request: Request, call_next):
        if request.method == 'POST':
            origin = request.headers.get('origin')
            if origin and origin != f'{request.url.scheme}://{request.headers.get("host")}':
                return error(403, 'origin_denied', 'Use the local CSVQL workspace')
            if request.url.path in {'/ask', '/query'}:
                if request.headers.get('content-type', '').split(';')[0].lower() != 'application/json':
                    return error(415, 'invalid_media_type', 'Send application/json')
        return await call_next(request)

    assets = Path(__file__).with_name('static')
    app.mount('/assets', StaticFiles(directory=assets), name='assets')

    @app.get('/', include_in_schema=False)
    def workspace():
        return FileResponse(assets / 'index.html', headers={
            'Content-Security-Policy': "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        })

    @app.get('/health')
    def health():
        availability = getattr(translator, 'available', None)
        return {'status': 'ok', 'ollama': availability() if availability else {'available': False}}

    @app.get('/datasets')
    def datasets():
        return {'datasets': list(schemas.values()), 'max_upload_bytes': limits.max_input_bytes}

    @app.post('/ask', response_model=QueryResponse, max_body_size=128 * 1024)
    def ask(body: AskRequest):
        return query_response(service.run(body.dataset_id, question=body.question))

    @app.post('/query', response_model=QueryResponse, max_body_size=128 * 1024)
    def query(body: SQLRequest):
        return query_response(service.run(body.dataset_id, sql=body.sql))

    @app.post('/datasets/upload', status_code=201, openapi_extra={'requestBody': {
        'required': True, 'content': {'text/csv': {'schema': {'type': 'string', 'format': 'binary'}}}}})
    async def upload(request: Request, x_filename: str = Header()):
        if request.headers.get('content-type', '').split(';')[0].lower() != 'text/csv':
            return error(415, 'invalid_media_type', 'Upload a text/csv body')
        x_filename = unquote(x_filename)
        if (len(x_filename) > 128 or x_filename.startswith('.') or
                any(c in '/\\:' or ord(c) < 32 or ord(c) == 127 for c in x_filename) or
                not x_filename.lower().endswith('.csv')):
            return error(422, 'invalid_filename', 'Use a plain filename ending in .csv')
        stem = re.sub(r'[^a-z0-9]+', '_', x_filename[:-4].lower()).strip('_')[:32] or 'data'
        dataset_id = f'csv_{stem}_{uuid4().hex}'
        temp = None
        try:
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            size = 0
            with tempfile.NamedTemporaryFile(dir=root, delete=False) as handle:
                temp = Path(handle.name)
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > limits.max_input_bytes:
                        return error(413, 'upload_too_large', f'Maximum upload size is {limits.max_input_bytes} bytes')
                    handle.write(chunk)
            schema = await run_in_threadpool(extract_schema, temp, dataset_id,
                                             max_bytes=limits.max_input_bytes, validate_all=True)
            path = root / f'{dataset_id}.csv'
            os.link(temp, path)
            service.datasets[dataset_id] = path
            schemas[dataset_id] = asdict(schema)
            return schemas[dataset_id]
        except CsvqlError as exc:
            return error(422, 'invalid_csv', str(exc).replace(str(temp), '[upload]'))
        except OSError:
            return error(500, 'storage_error', 'Could not save the CSV in the local dataset directory')
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)

    return app


app = create_app()
