"""Bounded execution through the original engine in a terminable subprocess."""
from dataclasses import dataclass
from decimal import Decimal
import json
import re
from pathlib import Path
import subprocess
import sys
import threading
import time

from csvql.ast import Boolean, Comparison
from csvql.errors import CsvqlError
from csvql.nl.breakdown import overall_count_sql
from csvql.nl.intent import IntentReviewer
from csvql.nl.schema import extract_schema
from csvql.nl.translator import Translator, prompt_data
from csvql.nl.validation import ValidationError, validate_sql


@dataclass(frozen=True)
class Limits:
    max_rows: int = 500
    max_input_bytes: int = 10 * 1024 * 1024
    max_result_bytes: int = 1024 * 1024
    max_groups: int = 10000
    max_sort_rows: int = 10000
    execution_seconds: float = 5.0

    def __post_init__(self):
        for value in (self.max_rows, self.max_input_bytes, self.max_result_bytes,
                      self.max_groups, self.max_sort_rows):
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError('Resource limits must be positive integers')
        if not 0 < self.execution_seconds <= 120:
            raise ValueError('Execution deadline must be between 0 and 120 seconds')


# A deliberately narrow check for explicit inclusive numeric thresholds.
# This detects omitted predicates without trying to infer the intended column.
_THRESHOLD = re.compile(r"\b(?:weighing|priced|earn(?:ing)?|mak(?:e|ing))\s+(at least|at most)\s+(-?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?)(?!\w|[,.][0-9])", re.I)


def check_thresholds(question, expression):
    required = {(('>=' if phrase.lower() == 'at least' else '<='), Decimal(number.replace(',', '')))
                for phrase, number in _THRESHOLD.findall(question)}
    if not required:
        return
    required -= {(node.operator, node.value) for node in mandatory_comparisons(expression)
                 if isinstance(node.value, Decimal)}
    if required:
        conditions = ', '.join(f'{op} {value}' for op, value in sorted(required))
        raise ValidationError(f'The question requests a numeric filter missing or bypassable in WHERE: {conditions}')


def mandatory_comparisons(node):
    if isinstance(node, Boolean):
        left, right = mandatory_comparisons(node.left), mandatory_comparisons(node.right)
        return left & right if node.operator == 'OR' else left | right
    return {node} if isinstance(node, Comparison) else set()


_ENGINEERS = re.compile(
    r"^(?P<prefix>\s*(?:(?:list|show|give me)\s+)?(?:the\s+)?(?:names?\s+of\s+)?(?:the\s+)?)"
    r"(?:engineers|engin(?:e)?ering\s+(?:people|ppl|employees))(?=\s+(?:in|who)\s)", re.I
)


def engineering_cohort(question, schema):
    """Resolve a positive, leading role reference against the sampled schema."""
    match = _ENGINEERS.match(question)
    if not match:
        return question, None
    for column in schema.columns:
        if column.name.casefold() != 'department':
            continue
        labels = [value for value in column.samples if value.casefold() == 'engineering']
        if len(labels) == 1:
            value = labels[0]
            explicit = f'{match["prefix"]}employees with {column.name} exactly {value} {question[match.end():].lstrip()}'
            return explicit, Comparison(column.name, '=', value)
    return question, None


class QueryService:
    """Dataset mappings are supplied by trusted server code, never clients."""
    def __init__(self, datasets: dict[str, Path], translator: Translator | None = None,
                 limits: Limits | None = None, *, intent_reviewer: IntentReviewer | None = None):
        self.datasets = dict(datasets)
        self.translator = translator
        self.intent_reviewer = (intent_reviewer if intent_reviewer is not None
                                else getattr(translator, 'review_intent', None))
        self.limits = limits or Limits()
        self._slots = threading.BoundedSemaphore(2)

    def run(self, dataset_id: str, *, sql: str = '', question: str | None = None) -> dict:
        started = time.perf_counter()
        timings = dict.fromkeys(('translation_ms', 'validation_ms', 'execution_ms',
                                 'serialization_ms', 'intent_ms', 'total_ms'), 0.0)
        response = {'status': 'error', 'dataset_id': dataset_id, 'question': question,
                    'sql': sql, 'validation_status': 'not_run', 'intent_status': 'not_run', 'columns': [], 'rows': [],
                    'row_count': 0, 'truncated': False, 'retry_count': 0,
                    'overall_count': None, 'overall_sql': None, 'suggestion': None,
                    'timings': timings, 'error': None}

        def failure(code, message):
            response['error'] = {'code': code, 'message': message}
            return response

        acquired = self._slots.acquire(blocking=False)
        try:
            if not acquired:
                return failure('busy', 'Two queries are already running; try again shortly')
            path = self.datasets.get(dataset_id)
            if path is None:
                return failure('dataset_not_found', 'Select an approved dataset')
            schema = extract_schema(path, dataset_id, max_bytes=self.limits.max_input_bytes)
            model_question, cohort = (question, None)
            if question is not None:
                prompt_data(question, schema)  # Enforce the contract for every provider.
                model_question, cohort = engineering_cohort(question, schema)
                if self.translator is None:
                    return failure('translation_unavailable', 'Configure a local Ollama model')
            feedback = ''
            for attempt in range(2):
                if question is not None:
                    before = time.perf_counter()
                    try:
                        translation = self.translator.translate(model_question, schema, feedback=feedback)
                    finally:
                        timings['translation_ms'] += (time.perf_counter() - before) * 1000
                    if translation.status != 'sql':
                        response['status'] = translation.status
                        response['message'] = translation.message
                        if translation.status == 'unsupported':
                            response['suggestion'] = 'Try a count, a filtered list, or a breakdown from this CSV.'
                        return response
                    sql = translation.sql
                    response['sql'] = sql
                    response['intent_status'] = 'not_run'
                    response['overall_sql'] = None
                before = time.perf_counter()
                try:
                    plan = validate_sql(sql, schema, max_rows=self.limits.max_rows)
                    if question is not None:
                        check_thresholds(question, plan.query['where'])
                        if cohort and cohort not in mandatory_comparisons(plan.query['where']):
                            raise ValidationError(
                                f'Apply {cohort.column} = {cohort.value!r} to every WHERE branch'
                            )
                    if question is not None:
                        overall_sql = overall_count_sql(question, plan.query)
                        if overall_sql is not None:
                            validate_sql(overall_sql, schema, max_rows=self.limits.max_rows)
                            response['overall_sql'] = overall_sql
                    response['validation_status'] = 'passed'
                except ValidationError as exc:
                    response['validation_status'] = 'failed'
                    if question is not None and attempt == 0 and exc.repairable:
                        feedback = f'SQL: {sql[:1000]}\nValidation error: {exc}'
                        if str(exc) in {"Expected FROM but got IDENT ('AS')", "Expected FROM but got IDENT ('as')"}:
                            feedback += '\nRemove AS and the output alias. Use the original column or aggregate.'
                        if re.match(r'\s*SELECT\s+DISTINCT\s+', sql, re.IGNORECASE):
                            feedback += ('\nFor a unique list, remove DISTINCT and GROUP BY the same '
                                         'selected columns before ORDER BY or LIMIT. Preserve filters.')
                        if str(exc).casefold() == "expected operator but got ident ('in')":
                            feedback += ('\nReplace each IN list with parenthesized equality comparisons joined by OR. '
                                         'Read the original question again and restore every requested filter, '
                                         'including numeric thresholds missing from the failed SQL.')
                            for phrase, number in _THRESHOLD.findall(question):
                                operator = '>=' if phrase.lower() == 'at least' else '<='
                                feedback += f' Include the requested WHERE predicate {operator} {number.replace(",", "")}. '
                        response['retry_count'] = 1
                        continue
                    else:
                        return failure('validation_error', str(exc))
                finally:
                    timings['validation_ms'] += (time.perf_counter() - before) * 1000
                if question is not None and self.intent_reviewer is not None:
                    before = time.perf_counter()
                    try:
                        candidate = (
                            f'Breakdown SQL: {sql}\nOverall count SQL: {response["overall_sql"]}'
                            if response['overall_sql'] else sql
                        )
                        review = self.intent_reviewer(question, schema, candidate)
                    except CsvqlError as exc:
                        response['intent_status'] = 'unavailable'
                        return failure('intent_unavailable', str(exc))
                    finally:
                        timings['intent_ms'] += (time.perf_counter() - before) * 1000
                    response['intent_status'] = review.status
                    if review.status == 'uncertain':
                        response.update(status='clarification', message=review.reason)
                        return response
                    if review.status != 'match':
                        if attempt == 0:
                            feedback = f'SQL: {sql[:1000]}\nIntent mismatch: {review.reason}'
                            response['retry_count'] = 1
                            continue
                        response['suggestion'] = (
                            'Try asking for the total first, then for the breakdown using the same filters.'
                            if response['overall_sql'] else
                            'Try asking for one result at a time and naming the filters or sort order you want.'
                        )
                        return failure('intent_mismatch', review.reason)
                request = dict(vars(self.limits), path=str(path), dataset_id=dataset_id,
                               sql=sql, overall_sql=response['overall_sql'])
                worker_started = time.perf_counter()
                try:
                    # subprocess.run kills and reaps the worker on timeout, including
                    # time spent reading input and serializing results.
                    process = subprocess.run([sys.executable, '-m', 'csvql.nl.worker'],
                                             input=json.dumps(request), capture_output=True, text=True,
                                             timeout=self.limits.execution_seconds)
                except subprocess.TimeoutExpired:
                    timings['execution_ms'] += (time.perf_counter() - worker_started) * 1000
                    return failure('execution_timeout', 'Query exceeded its deadline and was terminated')
                if process.returncode or len(process.stdout) > self.limits.max_result_bytes + 100000:
                    return failure('execution_error', 'Query worker failed or exceeded its output limit')
                payload = json.loads(process.stdout)
                if not payload['ok']:
                    # Do not expose trusted filesystem paths in public errors.
                    timings['execution_ms'] += (time.perf_counter() - worker_started) * 1000
                    message = payload['message'].replace(str(path), '[dataset]')
                    value = payload.get('numeric_value')
                    # Only retry a data-dependent failure when the question expressly
                    # asks to exclude the value. Never silently discard other data.
                    if (question is not None and attempt == 0 and value and
                        re.search(r'\b(?:exclud(?:e|ing)|skip|ignor(?:e|ing)|without)\s+[`"\']?'
                                  + re.escape(value) + r'(?!\w)', question, re.IGNORECASE)):
                        feedback = (f'SQL: {sql[:1000]}\nExecution error: {message}\n'
                                    f'Apply the requested exclusion to the aggregated column using '
                                    f'a WHERE comparison with the quoted text literal {value!r}. '
                                    'Keep all other filters.')
                        response['retry_count'] = 1
                        continue
                    if value is not None:
                        message += '. To exclude that text value, add an explicit WHERE filter.'
                    return failure('execution_error', message)
                result = payload['result']
                for key in ('execution_ms', 'serialization_ms'):
                    timings[key] += result.pop(key)
                response.update(result, status='success')
                return response
        except CsvqlError as exc:
            return failure('request_error', str(exc).replace(str(self.datasets.get(dataset_id, '')), '[dataset]')
                           if dataset_id in self.datasets else str(exc))
        except (OSError, ValueError, KeyError):
            return failure('service_error', 'Query service failed; check the local server configuration')
        finally:
            if acquired:
                self._slots.release()
            timings['total_ms'] = (time.perf_counter() - started) * 1000
