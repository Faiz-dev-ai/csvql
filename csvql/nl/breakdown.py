"""Derive a separate total for an explicitly requested grouped row count."""
from decimal import Decimal
import re

from csvql.ast import Aggregate, Boolean, Comparison, Negation


def _identifier(value):
    return '"' + value.replace('"', '""') + '"'


def _expression(node):
    if isinstance(node, Boolean):
        return f'({_expression(node.left)} {node.operator} {_expression(node.right)})'
    if isinstance(node, Negation):
        return f'NOT ({_expression(node.operand)})'
    if isinstance(node, Comparison):
        value = (format(node.value, 'f') if isinstance(node.value, Decimal)
                 else "'" + node.value.replace("'", "''") + "'")
        return f'{_identifier(node.column)} {node.operator} {value}'
    raise ValueError('Unsupported expression in count breakdown')


def overall_count_sql(question: str, query: dict) -> str | None:
    """Only row counts with an explicit overall-plus-breakdown request qualify."""
    if not query.get('group_by') or Aggregate('COUNT', None) not in query['select']:
        return None
    asks_total = re.search(r'\b(?:total|overall|entire dataset|across all)\b', question, re.I)
    asks_breakdown = re.search(r'\b(?:and|plus|along with)\b.*?\b(?:which|by|per|each|breakdown)\b',
                               question, re.I | re.S)
    if not (asks_total and asks_breakdown):
        return None
    sql = f'SELECT COUNT(*) FROM {_identifier(query["from"])}'
    if query['where'] is not None:
        sql += ' WHERE ' + _expression(query['where'])
    return sql
