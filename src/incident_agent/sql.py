"""Positive BigQuery SQL policy for a bounded subset of read-only queries."""

from sqlglot import ErrorLevel, exp, parse
from sqlglot.errors import SqlglotError

# Keep this grammar small. In particular, unknown functions, table functions,
# external connections, routines, scripts, locks, and SELECT INTO fail closed.
_ALLOWED_NODES = frozenset("""
Select From Table TableAlias Identifier Column Star Alias Literal Null Boolean
Distinct Where Group Having Order Ordered Limit Offset Join Subquery With CTE
Paren And Or Not EQ NEQ GT GTE LT LTE Is In Between Like Add Sub Mul Div Mod
Neg Count Sum Avg Min Max Round Abs Lower Upper Length Coalesce Cast DataType
DataTypeParam Case If Date Timestamp Interval Union
""".split())


class SQLDenied(ValueError):
    """The statement is outside the permitted grammar."""


def checked_select(statement: str) -> tuple[str, set[str], bool]:
    """Return rendered BigQuery SQL, physical table names, and explain mode."""
    if len(statement) > 4000 or any(token in statement for token in (";", "--", "/*", "#")):
        raise SQLDenied("SQL must be a single comment-free statement")
    sql = statement.strip()
    explain = sql.upper().startswith("EXPLAIN ")
    if explain:
        sql = sql.split(maxsplit=1)[1]
    try:
        statements = parse(sql, read="bigquery", error_level=ErrorLevel.RAISE)
        if len(statements) != 1 or not isinstance(statements[0], exp.Select):
            raise SQLDenied("Only SELECT and EXPLAIN SELECT are permitted")
        query = statements[0]
        if any(type(node).__name__ not in _ALLOWED_NODES for node in query.walk()):
            raise SQLDenied("SQL contains a disallowed operation or function")
        if any(table.find(exp.Star) for table in query.find_all(exp.Table)):
            raise SQLDenied("Wildcard tables are disallowed")
        # Qualifiers and derived relations are validated by SQLGlot's scope
        # traversal, so a nested CTE cannot hide an unrelated physical table.
        from sqlglot.optimizer.scope import traverse_scope

        tables = {
            ".".join(part.name for part in source.parts)
            for scope in traverse_scope(query)
            for _, source in scope.selected_sources.values()
            if isinstance(source, exp.Table)
        }
        if any(not name or any(char in name for char in "*$@") for name in tables):
            raise SQLDenied("Wildcard and decorated tables are disallowed")
        rendered = query.sql(dialect="bigquery", unsupported_level=ErrorLevel.RAISE)
    except SqlglotError:
        raise SQLDenied("SQL failed read-only parsing or rendering") from None
    return rendered, tables, explain
