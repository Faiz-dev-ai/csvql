"""Private subprocess entry point. Its parent enforces a wall-clock deadline."""
from contextlib import closing
from decimal import Decimal
import json
import sys
import time

from csvql.errors import CsvqlError, NumericAggregateError
from csvql.executor import execute
from csvql.nl.schema import extract_schema
from csvql.nl.validation import validate_sql


def run(request: dict) -> dict:
    schema = extract_schema(request['path'], request['dataset_id'], max_bytes=request['max_input_bytes'])
    plan = validate_sql(request['sql'], schema, max_rows=request['max_rows'])
    start = time.perf_counter()
    rows = []
    size = 0
    serialization = 0.0
    truncated = False
    with closing(execute(plan.query, request['path'], max_groups=request['max_groups'],
                         max_sort_rows=request['max_sort_rows'])) as stream:
        for row in stream:
            if len(rows) == plan.max_rows:
                truncated = True
                break
            before = time.perf_counter()
            normalized = {key: format(value, 'f') if isinstance(value, Decimal) else value
                          for key, value in row.items()}
            size += len(json.dumps(normalized, ensure_ascii=True, allow_nan=False).encode())
            serialization += time.perf_counter() - before
            if size > request['max_result_bytes']:
                raise CsvqlError('Result exceeds byte limit; select fewer columns or rows')
            rows.append(normalized)
    overall_count = None
    if request.get('overall_sql'):
        overall = validate_sql(request['overall_sql'], schema, max_rows=request['max_rows'])
        with closing(execute(overall.query, request['path'])) as stream:
            overall_count = next(stream)['COUNT(*)']
    elapsed = time.perf_counter() - start
    return {'overall_count': overall_count, 'rows': rows, 'columns': plan.columns, 'row_count': len(rows), 'truncated': truncated,
            'execution_ms': max(0.0, elapsed - serialization) * 1000,
            'serialization_ms': serialization * 1000}


def main():
    try:
        request = json.loads(sys.stdin.read(65536))
        result = {'ok': True, 'result': run(request)}
    except NumericAggregateError as exc:
        result = {'ok': False, 'message': str(exc)[:2000], 'numeric_value': exc.value[:120]}
    except CsvqlError as exc:
        result = {'ok': False, 'message': str(exc)}
    except Exception:
        result = {'ok': False, 'message': 'Execution failed unexpectedly'}
    sys.stdout.write(json.dumps(result, ensure_ascii=True, allow_nan=False))


if __name__ == '__main__':
    main()
