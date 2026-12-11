from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from csvql.errors import CsvqlError
from csvql.nl.intent import IntentReview
from csvql.nl.service import Limits, QueryService
from csvql.nl.translator import FakeTranslator, Translation


class ServiceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'data.csv'
        self.path.write_text('name,salary\nAda,2.5\nBen,10\nCara\n')
        self.service = QueryService({'people': self.path})

    def query(self, sql):
        return self.service.run('people', sql=sql)

    def test_results_and_serialization(self):
        result = self.query('SELECT SUM(salary), COUNT(*) FROM people')
        self.assertEqual(result['status'], 'success')
        self.assertEqual(result['rows'], [{'SUM(salary)': '12.5', 'COUNT(*)': 3}])
        self.assertGreater(result['timings']['total_ms'], result['timings']['execution_ms'])
        result = self.query("SELECT * FROM people WHERE name = 'Cara'")
        self.assertIsNone(result['rows'][0]['salary'])

    def test_empty_columns_and_truncation(self):
        result = self.query('SELECT name FROM people LIMIT 0')
        self.assertEqual(result['columns'], ['name'])
        self.assertEqual(result['rows'], [])
        self.service.limits = replace(self.service.limits, max_rows=2)
        self.assertTrue(self.query('SELECT * FROM people')['truncated'])
        self.assertFalse(self.query('SELECT * FROM people LIMIT 2')['truncated'])

    def test_rejection_never_launches_worker(self):
        with patch('csvql.nl.service.subprocess.run') as worker:
            self.assertEqual(self.query('SELECT * FROM secret')['error']['code'], 'validation_error')
            self.assertEqual(self.service.run('../secret', sql='SELECT * FROM people')['error']['code'], 'dataset_not_found')
            worker.assert_not_called()

    def test_real_timeout_and_resource_limits(self):
        self.service.limits = replace(self.service.limits, execution_seconds=0.000001)
        self.assertEqual(self.query('SELECT * FROM people')['error']['code'], 'execution_timeout')
        self.service.limits = Limits(max_sort_rows=1)
        self.assertEqual(self.query('SELECT * FROM people ORDER BY salary')['error']['code'], 'execution_error')
        self.service.limits = Limits(max_result_bytes=1)
        self.assertEqual(self.query('SELECT * FROM people')['error']['code'], 'execution_error')

    def test_fake_and_clarification(self):
        self.service.translator = FakeTranslator({'count': Translation('sql', 'SELECT COUNT(*) FROM people')})
        self.assertEqual(self.service.run('people', question='count')['rows'], [{'COUNT(*)': 3}])
        self.assertEqual(self.service.run('people', question='?')['status'], 'clarification')

    def test_exactly_one_repair_and_no_unauthorized_retry(self):
        class Repair:
            calls = 0
            def translate(inner, question, schema, *, feedback=''):
                inner.calls += 1
                return Translation('sql', 'SELECT missing FROM people' if not feedback else 'SELECT name FROM people')
        translator = Repair()
        self.service.translator = translator
        result = self.service.run('people', question='names')
        self.assertEqual(result['status'], 'success')
        self.assertEqual(result['retry_count'], 1)
        self.assertEqual(translator.calls, 2)
        self.service.translator = FakeTranslator({'bad': Translation('sql', 'SELECT * FROM secret')})
        self.assertEqual(self.service.run('people', question='bad')['retry_count'], 0)
        self.service.translator = FakeTranslator({'bad': Translation('sql', 'SELECT missing FROM people')})
        result = self.service.run('people', question='bad')
        self.assertEqual(result['status'], 'error')
        self.assertEqual(result['retry_count'], 1)

    def test_concurrency_admission(self):
        self.service._slots.acquire()
        self.service._slots.acquire()
        self.assertEqual(self.query('SELECT * FROM people')['error']['code'], 'busy')
        self.service._slots.release()
        self.service._slots.release()

    def test_retries_explicit_exclusion_for_nonnumeric_aggregate(self):
        self.path.write_text('name,salary\nAda,2.5\nBen,10\nCara,NA\n')
        calls = []

        class Repair:
            def translate(inner, question, schema, *, feedback=''):
                calls.append(feedback)
                sql = 'SELECT AVG(salary) FROM people'
                if feedback:
                    sql += " WHERE salary != 'NA'"
                return Translation('sql', sql)

        self.service.translator = Repair()
        result = self.service.run('people', question='Average salary, excluding NA')
        self.assertEqual(result['rows'], [{'AVG(salary)': '6.25'}])
        self.assertEqual(result['retry_count'], 1)
        self.assertIn('Execution error', calls[-1])
        calls.clear()
        result = self.service.run('people', question='Average salary')
        self.assertEqual(result['error']['code'], 'execution_error')
        self.assertEqual(result['validation_status'], 'passed')
        self.assertEqual(len(calls), 1)
        self.assertGreater(result['timings']['execution_ms'], 0)
        self.assertEqual(self.query('SELECT AVG(salary) FROM people')['status'], 'error')

    def test_alias_feedback_keeps_full_candidate_for_correction(self):
        calls = []

        class Repair:
            def translate(inner, question, schema, *, feedback=''):
                calls.append(feedback)
                return Translation('sql', 'SELECT COUNT(*) FROM people' if feedback else
                                   'SELECT COUNT(*) AS count FROM people')

        self.service.translator = Repair()
        result = self.service.run('people', question='Count rows')
        self.assertEqual(result['rows'], [{'COUNT(*)': 3}])
        self.assertEqual(result['retry_count'], 1)
        self.assertIn('SELECT COUNT(*) AS count FROM people', calls[-1])
        self.assertIn('Remove AS', calls[-1])

    def test_in_repair_feedback_and_compound_filter(self):
        self.path.write_text('island,year,mass\nDream,2008,4000\nDream,2009,4100\n'
                             'Biscoe,2008,4200\nBiscoe,2009,3999\nBiscoe,2007,5000\n')
        calls = []

        class Repair:
            def translate(inner, question, schema, *, feedback=''):
                calls.append(feedback)
                if not feedback:
                    return Translation('sql', 'SELECT island, COUNT(*) FROM people '
                                       'WHERE year IN (2008, 2009) GROUP BY island')
                return Translation('sql', 'SELECT island, COUNT(*) FROM people '
                                   'WHERE (year = 2008 OR year = 2009) AND mass >= 4000 '
                                   'GROUP BY island ORDER BY COUNT(*) DESC LIMIT 2')

        self.service.translator = Repair()
        result = self.service.run('people', question='Top two islands by count in 2008 or 2009, mass at least 4000')
        self.assertIn('parenthesized equality', calls[-1])
        self.assertIn('numeric thresholds', calls[-1])
        self.assertEqual(result['retry_count'], 1)
        self.assertEqual(result['rows'], [{'island': 'Dream', 'COUNT(*)': 2},
                                          {'island': 'Biscoe', 'COUNT(*)': 1}])

    def test_missing_explicit_mass_threshold_never_reaches_execution(self):
        self.service.translator = FakeTranslator({
            'Show people weighing at least 4,000 g': Translation('sql', 'SELECT name FROM people')
        })
        with patch('csvql.nl.service.subprocess.run') as worker:
            result = self.service.run('people', question='Show people weighing at least 4,000 g')
        self.assertEqual(result['validation_status'], 'failed')
        self.assertIn('>= 4000', result['error']['message'])
        worker.assert_not_called()

    def test_or_branch_cannot_bypass_explicit_threshold(self):
        question = 'Show people weighing at least 4,000 g'
        self.service.translator = FakeTranslator({
            question: Translation('sql', "SELECT name FROM people WHERE name = 'Ada' OR salary >= 4000")
        })
        with patch('csvql.nl.service.subprocess.run') as worker:
            self.assertIn('bypassable', self.service.run('people', question=question)['error']['message'])
            worker.assert_not_called()

    def test_earnings_cutoff_applies_to_both_cities(self):
        question = 'List people in Pune or Bengaluru who make at least 300000.'
        self.service.translator = FakeTranslator({
            question: Translation('sql', "SELECT name FROM people WHERE name = 'Ada' OR salary >= 300000")
        })
        with patch('csvql.nl.service.subprocess.run') as worker:
            result = self.service.run('people', question=question)
            self.assertIn('bypassable', result['error']['message'])
            worker.assert_not_called()

    def test_engineering_cohort_cannot_include_contrast_sales_row(self):
        self.path.write_text('name,department,city,salary\n'
                             'Ada,Engineering,Pune,400000\nBen,Sales,Pune,500000\n'
                             'Cara,Engineering,Bengaluru,300000\nDan,Engineering,Pune,299999\n')
        question = 'List names of engineers in Pune or Bengaluru who make at least 300000.'
        calls = []

        class Repair:
            def translate(inner, request, schema, *, feedback=''):
                calls.append((request, feedback))
                sql = ("SELECT name FROM people WHERE (city = 'Pune' OR city = 'Bengaluru') "
                       "AND salary >= 300000")
                if feedback:
                    sql += " AND department = 'Engineering'"
                return Translation('sql', sql)

        self.service.translator = Repair()
        result = self.service.run('people', question=question)
        self.assertEqual(result['rows'], [{'name': 'Ada'}, {'name': 'Cara'}])
        self.assertEqual(result['retry_count'], 1)
        self.assertIn("department = 'Engineering'", calls[-1][1])
        self.assertEqual(result['question'], question)

    def test_distinct_list_is_repaired_as_grouped_projection(self):
        self.path.write_text('island\nDream\nBiscoe\nDream\nTorgersen\n')
        calls = []

        class Repair:
            def translate(inner, question, schema, *, feedback=''):
                calls.append(feedback)
                sql = ('SELECT island FROM people GROUP BY island ORDER BY island'
                       if feedback else 'SELECT DISTINCT island FROM people')
                return Translation('sql', sql)

        self.service.translator = Repair()
        result = self.service.run('people', question='List the island types')
        self.assertIn('remove DISTINCT', calls[-1])
        self.assertEqual(result['rows'], [{'island': 'Biscoe'}, {'island': 'Dream'}, {'island': 'Torgersen'}])
        self.assertEqual(result['row_count'], 3)

    def test_intent_check_prevents_execution_when_filter_is_still_missing(self):
        question = 'giv me only ada plz'
        self.service.translator = FakeTranslator({question: Translation('sql', 'SELECT name FROM people')})
        self.service.intent_reviewer = lambda *args: IntentReview('mismatch', 'Missing name filter')
        with patch('csvql.nl.service.subprocess.run') as worker:
            result = self.service.run('people', question=question)
            self.assertEqual(result['error']['code'], 'intent_mismatch')
            self.assertEqual(result['intent_status'], 'mismatch')
            self.assertEqual(result['retry_count'], 1)
            worker.assert_not_called()

    def test_intent_review_rechecks_repaired_sort_before_execution(self):
        question = 'top two salaryy names higest first pls'

        class Repair:
            def translate(inner, request, schema, *, feedback=''):
                direction = 'DESC' if feedback else 'ASC'
                return Translation('sql', f'SELECT name FROM people ORDER BY salary {direction} LIMIT 2')

        reviewed = []

        def review(request, schema, sql):
            reviewed.append(sql)
            if 'ASC' in sql:
                return IntentReview('mismatch', 'Highest salary must sort descending.')
            return IntentReview('match', 'Descending salary and two rows.')

        self.service.translator = Repair()
        self.service.intent_reviewer = review
        result = self.service.run('people', question=question)
        self.assertEqual(result['intent_status'], 'match')
        self.assertEqual(len(reviewed), 2)
        self.assertEqual(result['rows'], [{'name': 'Ben'}, {'name': 'Ada'}])

    def test_unavailable_intent_review_fails_closed_and_manual_sql_still_runs(self):
        question = 'show ada'
        sql = "SELECT name FROM people WHERE name = 'Ada'"
        self.service.translator = FakeTranslator({question: Translation('sql', sql)})

        def unavailable(*args):
            raise CsvqlError('Invalid reviewer response')

        self.service.intent_reviewer = unavailable
        with patch('csvql.nl.service.subprocess.run') as worker:
            result = self.service.run('people', question=question)
            self.assertEqual(result['error']['code'], 'intent_unavailable')
            worker.assert_not_called()
        result = self.query(sql)
        self.assertEqual(result['rows'], [{'name': 'Ada'}])
        self.assertEqual(result['intent_status'], 'not_run')

    def test_uncertain_intent_requests_clarification_without_execution(self):
        question = 'giv me the good ones'
        self.service.translator = FakeTranslator({question: Translation('sql', 'SELECT name FROM people')})
        self.service.intent_reviewer = lambda *args: IntentReview('uncertain', 'Which metric defines good?')
        with patch('csvql.nl.service.subprocess.run') as worker:
            result = self.service.run('people', question=question)
            self.assertEqual(result['status'], 'clarification')
            self.assertEqual(result['message'], 'Which metric defines good?')
            worker.assert_not_called()

    def test_explicit_total_and_breakdown_share_filters_even_when_breakdown_is_capped(self):
        from dataclasses import replace
        self.path.write_text("island,label\nBiscoe,O'Brien\nDream,O'Brien\nDream,O'Brien\nTorgersen,Other\n")
        self.service.limits = replace(self.service.limits, max_rows=1)
        question = "how many O'Brien rows in the entire dataset and which island"
        sql = "SELECT island, COUNT(*) FROM people WHERE label = 'O''Brien' GROUP BY island ORDER BY island"
        self.service.translator = FakeTranslator({question: Translation('sql', sql)})
        reviewed = []

        def review(question, schema, candidate):
            reviewed.append(candidate)
            return IntentReview('match', 'Both outputs use the same filter.')

        self.service.intent_reviewer = review
        result = self.service.run('people', question=question)
        self.assertEqual(result['rows'], [{'island': 'Biscoe', 'COUNT(*)': 1}])
        self.assertTrue(result['truncated'])
        self.assertEqual(result['overall_count'], 3)
        self.assertIn("Overall count SQL: SELECT COUNT(*)", reviewed[0])
        self.assertIn("WHERE \"label\" = 'O''Brien'", result['overall_sql'])

    def test_manual_grouped_count_does_not_add_total(self):
        result = self.query('SELECT name, COUNT(*) FROM people GROUP BY name')
        self.assertEqual(result['status'], 'success')
        self.assertIsNone(result['overall_count'])
        self.assertIsNone(result['overall_sql'])
