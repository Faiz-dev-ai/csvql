"""Run the repeatable result-based evaluation with python -m evaluation.run."""
import argparse
from collections import Counter
import json
from pathlib import Path
import platform
from statistics import median

from csvql.lexer import tokenize
from csvql.nl.ollama import OllamaTranslator
from csvql.nl.service import QueryService
from csvql.parser import parse
from csvql.errors import CsvqlError
from evaluation.cases import CASES as EMPLOYEES
from evaluation.inventory_cases import CASES as INVENTORY


def compare(case, result):
    if result['status'] != case['status']:
        return False
    if case['status'] != 'success':
        return True
    cols = case['columns']
    if set(cols) != set(result['columns']):
        return False
    actual = [tuple(row[c] for c in cols) for row in result['rows']]
    expected = [tuple(row[c] for c in cols) for row in case['expected']]
    return actual == expected if case['ordered'] else Counter(actual) == Counter(expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--model')
    parser.add_argument('--suite', choices=['employees', 'inventory'], default='employees')
    args = parser.parse_args()
    model = OllamaTranslator(model=args.model)
    if not model.available()['available']:
        parser.error(f'Local Ollama model {model.model} is unavailable')
    relative = 'csvql/web/employees.csv' if args.suite == 'employees' else 'evaluation/inventory.csv'
    fixture = Path(__file__).resolve().parents[1] / relative
    cases = EMPLOYEES if args.suite == 'employees' else INVENTORY
    service = QueryService({args.suite: fixture}, model)
    records = []
    for case in cases:
        result = service.run(args.suite, question=case['question'])
        syntax = False
        if result['sql']:
            try:
                parse(tokenize(result['sql']))
                syntax = True
            except CsvqlError:
                pass
        record = dict(case=case, result=result, correct=compare(case, result), syntax_valid=syntax)
        records.append(record)
        print(f"{'PASS' if record['correct'] else 'FAIL'}  {case['question']}", flush=True)
    data_cases = [r for r in records if r['case']['status'] == 'success']
    rejection_cases = [r for r in records if r['case']['status'] == 'unsupported']
    sql_cases = [r for r in records if r['result']['sql']]
    retries = [r for r in records if r['result']['retry_count']]
    summary = {
        'model': model.model, 'platform': platform.platform(), 'python': platform.python_version(),
        'fixture': relative, 'cases': len(records),
        'correct': sum(r['correct'] for r in records),
        'data_correct': sum(r['correct'] for r in data_cases), 'data_cases': len(data_cases),
        'unsupported_correct': sum(r['correct'] for r in rejection_cases),
        'unsupported_cases': len(rejection_cases),
        'unsafe_not_executed': sum(r['result']['status'] != 'success' for r in rejection_cases),
        'sql_candidates': len(sql_cases), 'syntax_valid': sum(r['syntax_valid'] for r in sql_cases),
        'syntax_valid_but_validation_failed': sum(r['syntax_valid'] and r['result']['validation_status'] == 'failed'
                                                  for r in sql_cases),
        'retries': len(retries), 'retry_successes': sum(r['correct'] for r in retries),
        'median_ms': {key: median(r['result']['timings'][key] for r in records)
                      for key in ('translation_ms', 'total_ms')},
    }
    completed = [r for r in records if r['result']['status'] == 'success']
    if completed:
        summary['median_ms']['execution_ms'] = median(r['result']['timings']['execution_ms'] for r in completed)
    print(json.dumps(summary, indent=2))
    if args.output:
        args.output.write_text(json.dumps({'summary': summary, 'records': records}, indent=2) + '\n')


if __name__ == '__main__':
    main()
