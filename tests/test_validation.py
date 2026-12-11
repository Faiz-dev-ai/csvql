import unittest

from csvql.nl.schema import Column, Schema
from csvql.nl.validation import ValidationError, validate_sql


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.schema = Schema('employees', tuple(Column(n, 'unknown', (), 0, 0)
                             for n in ('name', 'salary', 'city', 'SELECT', 'First Name')), 0, 100)

    def test_unsafe_and_unsupported_queries(self):
        for sql in ('DROP TABLE employees', 'DELETE FROM employees',
                    'UPDATE employees SET salary = 0', 'INSERT INTO employees VALUES (1)',
                    'ALTER TABLE employees', 'SELECT * FROM employees; SELECT * FROM employees',
                    'SELECT * FROM employees JOIN secrets',
                    "SELECT * FROM employees WHERE name LIKE 'A%'",
                    'SELECT * FROM "../secrets"', 'SELECT * FROM secrets',
                    'SELECT * FROM employees extra', '', 'SELECT * FROM employees;;'):
            with self.subTest(sql=sql), self.assertRaises(ValidationError):
                validate_sql(sql, self.schema)

    def test_columns_in_all_branches_and_clauses(self):
        for suffix in ('WHERE name = \'x\' OR unknown = 1', 'ORDER BY unknown', 'GROUP BY unknown'):
            with self.subTest(suffix=suffix), self.assertRaises(ValidationError):
                validate_sql('SELECT name FROM employees ' + suffix, self.schema)
        with self.assertRaises(ValidationError):
            validate_sql('SELECT SUM(unknown) FROM employees', self.schema)

    def test_grouping_and_output_labels(self):
        for sql in ('SELECT name, SUM(salary) FROM employees',
                    'SELECT name, name FROM employees', 'SELECT * FROM employees GROUP BY city'):
            with self.assertRaises(ValidationError):
                validate_sql(sql, self.schema)

    def test_quoting_and_injection_as_literal(self):
        result = validate_sql('SELECT "SELECT", "First Name" FROM employees WHERE name = \'DROP TABLE employees;\'', self.schema)
        self.assertEqual(result.columns, ['SELECT', 'First Name'])

    def test_limits(self):
        for suffix, limit in (('', 6), (' LIMIT 1000', 6), (' LIMIT 2', 2), (' LIMIT 0', 0)):
            self.assertEqual(validate_sql('SELECT * FROM employees' + suffix, self.schema, max_rows=5).query['limit'], limit)

    def test_unauthorized_dataset_not_repairable(self):
        with self.assertRaises(ValidationError) as error:
            validate_sql('SELECT * FROM secrets', self.schema)
        self.assertFalse(error.exception.repairable)
