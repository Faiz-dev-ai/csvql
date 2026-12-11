"""Exhaust a bounded Boolean domain against independent three-valued truth tables."""
from itertools import permutations, product
from pathlib import Path
import csv
import tempfile
import unittest

from csvql.executor import execute
from csvql.lexer import tokenize
from csvql.parser import parse


DOMAIN = (True, False, None)
AND = ((True, False, None), (False, False, False), (None, False, None))
OR = ((True, True, True), (True, False, None), (True, None, None))
NOT = {True: False, False: True, None: None}


def binary(operator, a, b):
    return {'AND': AND, 'OR': OR}[operator][DOMAIN.index(a)][DOMAIN.index(b)]


class FilterCombinationTests(unittest.TestCase):
    def test_grouping_negation_and_permuted_columns(self):
        names = ('a', 'b', 'c')
        rows = [dict(zip(names, values)) for values in product(DOMAIN, repeat=3)]
        cells = {True: '1', False: '0', None: 'NA'}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'truth.csv'
            with path.open('w', newline='') as stream:
                writer = csv.writer(stream)
                writer.writerow(('id', *names))
                for index, row in enumerate(rows):
                    writer.writerow((index, *(cells[row[name]] for name in names)))
            for order, operators, grouped_left, negate in product(
                permutations(names), product(('AND', 'OR'), repeat=2),
                (False, True), (False, True)
            ):
                a, b, c = order
                first, second = operators
                expr = (f'({a} = 1 {first} {b} = 1) {second} {c} = 1'
                        if grouped_left else f'{a} = 1 {first} ({b} = 1 {second} {c} = 1)')
                if negate:
                    expr = f'NOT ({expr})'
                expected = []
                for index, row in enumerate(rows):
                    x, y, z = (row[name] for name in order)
                    result = (binary(second, binary(first, x, y), z) if grouped_left
                              else binary(first, x, binary(second, y, z)))
                    if negate:
                        result = NOT[result]
                    if result is True:
                        expected.append(str(index))
                with self.subTest(expression=expr):
                    plan = parse(tokenize(f'SELECT id FROM truth WHERE {expr}'))
                    self.assertEqual([r['id'] for r in execute(plan, path)], expected)
