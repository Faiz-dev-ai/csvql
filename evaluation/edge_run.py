"""Run the workshop cases and the original uploaded penguin regression."""
import argparse
import json
from pathlib import Path

from csvql.nl.ollama import OllamaTranslator
from csvql.nl.service import QueryService
from evaluation.run import compare


def data(question, columns, rows, ordered=False):
    return dict(question=question, columns=columns, status='success', ordered=ordered,
                expected=[dict(zip(columns, row)) for row in rows])


CASES = [
    data('List only Item Name for rows where GROUP is Office.', ['Item Name'],
         [('Red Pen',), ('Blue Pen',), ('Binder',), ('Spare Clip',)]),
    data('Count rows by GROUP, sorted alphabetically by GROUP.', ['GROUP', 'COUNT(*)'],
         [('Kitchen', 3), ('Office', 4), ('Travel', 1)], True),
    data('Find the average Unit Price for Office, excluding NA.', ['AVG(Unit Price)'], [('4.50',)]),
    data('Show Item Name and Unit Price for the top 3 highest prices, excluding NA and empty text. Sort price descending then Item Name ascending.',
         ['Item Name', 'Unit Price'], [('Travel Cup', '9.00'), ('Large Mug', '8.00'), ('Blue Pen', '4.50')], True),
    data('List only Item Name for Office or Kitchen rows from 2024 or 2025 priced at least 4.50.',
         ['Item Name'], [('Red Pen',), ('Blue Pen',), ('Large Mug',), ('Tea Cup',)]),
    data('Return only Item Name where stock equals zero.', ['Item Name'], [('Small Mug',)]),
    data('How many stock cells are present? Count stock, not all rows.', ['COUNT(stock)'], [(7,)]),
    data('Return only Item Name for exact empty text in Unit Price.', ['Item Name'], [('Spare Clip',)]),
    data('Show only Item Name for GROUP Garden.', ['Item Name'], []),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('penguins', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    fixture = Path(__file__).with_name('workshop.csv')
    model = OllamaTranslator()
    if not model.available()['available']:
        parser.error('Configured local model unavailable')
    service = QueryService({'workshop': fixture, args.penguins.stem: args.penguins}, model)
    penguins = data(
        'For 2008 or 2009 only, count Adelie or Chinstrap penguins weighing at least 4,000 g. Exclude rows where body_mass_g is the literal text NA. Group by island and return only the two islands with the highest counts, highest first.',
        ['island', 'COUNT(*)'], [('Dream', 20), ('Biscoe', 11)], True)
    records = []
    for dataset, case in [(args.penguins.stem, penguins), *(('workshop', case) for case in CASES)]:
        result = service.run(dataset, question=case['question'])
        outcome = 'correct' if compare(case, result) else ('wrong_rows' if result['status'] == 'success' else result['status'])
        records.append(dict(case=case, result=result, outcome=outcome))
        print(outcome, case['question'], result['sql'], result['error'], flush=True)
    args.output.write_text(json.dumps({'model': model.model, 'records': records}, indent=2) + '\n')


if __name__ == '__main__':
    main()
