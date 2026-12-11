"""Second fixture, designed after the employee prompt was finalized."""

def case(question, columns, rows, *, ordered=False):
    return {'question': question, 'columns': columns, 'ordered': ordered, 'status': 'success',
            'expected': [dict(zip(columns, row)) for row in rows]}


CASES = [
    case('List Item Name for Office items.', ['Item Name'], [('Notebook',), ('Pen',), ('Pencil',)]),
    case('Show Item Name and Unit Price of items priced above 5, ordered from highest price to lowest.',
         ['Item Name', 'Unit Price'], [('Bag', '18.00'), ('Mug', '7.50'), ('Plate', '5.25')], ordered=True),
    case('Show the GROUP and the count of rows in each group.', ['GROUP', 'COUNT(*)'],
         [('Office', 3), ('Kitchen', 3), ('Travel', 3)]),
    case('What is the total stock for the Kitchen group?', ['SUM(stock)'], [('21',)]),
    case('Return Item Name for items with stock above 20 and Unit Price below 2.',
         ['Item Name'], [('Pen',), ('Pencil',)]),
    case('List Item Name for items with zero stock.', ['Item Name'], [('Spoon',)]),
    case('What is the maximum Unit Price for Office items?', ['MAX(Unit Price)'], [('3.50',)]),
    case('Show the two Item Name values with the highest stock, highest first.',
         ['Item Name'], [('Pen',), ('Pencil',)], ordered=True),
    case('Return Item Name for records with the exact text unknown in Unit Price.',
         ['Item Name'], [('Mat',)]),
    case('Return Item Name for records whose Unit Price is an empty string.',
         ['Item Name'], [('Case',)]),
    case('List Item Name values from the Garden group.', ['Item Name'], []),
    case('Count how many rows are in Travel.', ['COUNT(*)'], [(3,)]),
]
