"""A bounded multi-dialect SQL parser.

The parser accepts SELECT (joins, derived tables, CTEs including bounded
WITH RECURSIVE, set operations, aggregates, window functions, DISTINCT ON, and
JSON operators), INSERT ... SELECT / UPDATE / DELETE with RETURNING and dialect
upserts, DDL (tables, indexes, views, triggers, ALTER, TRUNCATE), PRAGMA,
transactions and savepoints, EXPLAIN, SHOW, SET, DISCARD, and SQLite
ATTACH/DETACH. Dialect adapters gate syntax that a dialect does not support. It
is not a full PostgreSQL, MySQL, or SQLite grammar; unsupported syntax raises a
clear error instead of being silently rewritten.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, fields, replace

from .base import SqlAdapter, resolve_sql_adapter
from .dialect import INTERVAL_UNITS, Dialect
from .errors import SQLError, SQLSyntaxError


@dataclass(frozen=True)
class Token:
    kind: str
    value: str
    quoted: bool = False


MAX_EXPRESSION_DEPTH = 200
MAX_SQL_BYTES = 4_000_000

# Spellings a DEFAULT may use for the engine clock. Each maps onto the one
# temporal name the executor answers, so a default and a SELECT NOW() can
# never disagree about what "now" is.
_TEMPORAL_DEFAULT_NAMES = {
    "now": "current_timestamp",
    "current_timestamp": "current_timestamp",
    "localtimestamp": "current_timestamp",
    "sysdate": "current_timestamp",
    "current_date": "current_date",
    "curdate": "current_date",
    "current_time": "current_time",
    "curtime": "current_time",
    "localtime": "current_time",
}


KEYWORDS = {
    "SELECT",
    "FROM",
    "WHERE",
    "ORDER",
    "GROUP",
    "BY",
    "HAVING",
    "LIMIT",
    "OFFSET",
    "AS",
    "AND",
    "OR",
    "NOT",
    "IS",
    "NULL",
    "IN",
    "LIKE",
    "ILIKE",
    "GLOB",
    "BETWEEN",
    "ASC",
    "DESC",
    "TRUE",
    "FALSE",
    "SHOW",
    "SET",
    "TO",
    "BEGIN",
    "START",
    "COMMIT",
    "ROLLBACK",
    "SAVEPOINT",
    "RELEASE",
    "WORK",
    "TRANSACTION",
    "DISCARD",
    "ALL",
    "DISTINCT",
    "INSERT",
    "INTO",
    "VALUES",
    "UPDATE",
    "DELETE",
    "SET",
    "RETURNING",
    "CREATE",
    "VIEW",
    "TRIGGER",
    "BEFORE",
    "AFTER",
    "INSTEAD",
    "FOR",
    "EACH",
    "OF",
    "STATEMENT",
    "TEMP",
    "TEMPORARY",
    "DROP",
    "TABLE",
    "INDEX",
    "UNIQUE",
    "USING",
    "CONCURRENTLY",
    "ALTER",
    "ADD",
    "RENAME",
    "COLUMN",
    "TRUNCATE",
    "DUPLICATE",
    "OVER",
    "WINDOW",
    "PARTITION",
    "ROWS",
    "RANGE",
    "PRECEDING",
    "FOLLOWING",
    "CURRENT",
    "ROW",
    "UNBOUNDED",
    "FILTER",
    "AUTOINCREMENT",
    "AUTO_INCREMENT",
    "WITHOUT",
    "ROWID",
    "IF",
    "PRIMARY",
    "KEY",
    "EXPLAIN",
    "QUERY",
    "PLAN",
    "ANALYZE",
    "VERBOSE",
    "FORMAT",
    "JSON",
    "WITH",
    "RECURSIVE",
    "UNION",
    "INTERSECT",
    "EXCEPT",
    "JOIN",
    "INNER",
    "LEFT",
    "RIGHT",
    "FULL",
    "CROSS",
    "OUTER",
    "ON",
    "USING",
    "EXISTS",
    "LATERAL",
    "NATURAL",
    "COLLATE",
    "EXTRACT",
    "CASE",
    "WHEN",
    "THEN",
    "ELSE",
    "END",
    "CONFLICT",
    "DO",
    "NOTHING",
    "REPLACE",
    "IGNORE",
    "PRAGMA",
    "ATTACH",
    "DETACH",
    "DATABASE",
    "FOREIGN",
    "REFERENCES",
    "CONSTRAINT",
    "CASCADE",
    "RESTRICT",
    "ACTION",
    "NO",
    "DEFAULT",
    "MATCH",
    "DEFERRABLE",
    "INITIALLY",
    "DEFERRED",
    "IMMEDIATE",
}

CLAUSE_KEYWORDS = {
    "FROM",
    "WHERE",
    "GROUP",
    "HAVING",
    "ORDER",
    "LIMIT",
    "OFFSET",
    "JOIN",
    "INNER",
    "LEFT",
    "RIGHT",
    "FULL",
    "CROSS",
    "OUTER",
    "ON",
    "USING",
    # The paging words close a table reference even though they are not
    # reserved, so `FROM t FETCH FIRST 1 ROWS ONLY` does not read `FETCH` as an
    # alias.
    "FETCH",
    "FIRST",
    "NEXT",
    "ONLY",
    "TIES",
}


_BACKSLASH_ESCAPES = {
    "0": "\0",
    "b": "\b",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "Z": "\x1a",
}


#: Multi-character operators keyed by their first character, longest first so
#: ``<=>`` wins over ``<=`` and ``->>`` over ``->``.
MULTI_CHAR_OPERATORS = {
    "#": ("#>>", "#>"),
    "<": ("<->", "<=>", "<=", "<>", "<@"),
    "-": ("->>", "->"),
    ">": (">=",),
    "!": ("!=",),
    "@": ("@>",),
    "|": ("||",),
}
PUNCTUATION = frozenset("(),;.*+-/=<>@%[]")
IDENT_RUN = re.compile(r"[\w$]+")
NUMBER_RUN = re.compile(r"[\d.]+")
COMMENT_STARTS = frozenset("/-#")

# A statement issued with its literals inline differs from the next one only in
# those values, so one parse tree can serve the whole run. The scan is a single
# regex pass instead of a full tokenize: it only has to find where each literal
# starts and ends, and `literal_shape` refuses any text where a scanner and the
# tokenizer could disagree.
_SHAPE_SCAN = re.compile(
    r"'(?:[^'\\]|'')*'"
    r"|\d+(?:\.\d*)?(?:[eE][-+]?\d+)?"
    r"|\.\d+(?:[eE][-+]?\d+)?"
    r"|[A-Za-z_][A-Za-z_0-9]*"
    r"|\?\d*"
    r"|\S"
)
_SHAPE_UNSAFE = re.compile(r"--|/\*|[#\"`\[\]$@:\\]")
_SHAPE_FIELDS: dict[type, tuple[str, ...]] = {}


def literal_shape(sql: str) -> tuple[str | None, list | None]:
    """Split a statement into a literal-free shape key and its values.

    Two statements with the same key parse to the same tree shape, so the tree
    can be rebuilt by substituting the values. Returns ``(None, None)`` for any
    text the scanner cannot read exactly as the tokenizer would: comments,
    quoted identifiers, dollar quotes, named parameters, and backslash escapes.
    """
    if _SHAPE_UNSAFE.search(sql) is not None:
        return None, None
    key: list[str] = []
    values: list = []
    for token in _SHAPE_SCAN.findall(sql):
        first = token[0]
        if first == "'":
            if len(token) < 2 or token[-1] != "'":
                return None, None
            key.append("\x00s")
            values.append(token[1:-1].replace("''", "'"))
            continue
        if first.isdigit() or (first == "." and len(token) > 1):
            try:
                if any(c in token for c in ".eE"):
                    number = float(token)
                    if not math.isfinite(number):
                        return None, None
                else:
                    number = int(token)
            except (ValueError, OverflowError):
                return None, None
            key.append("\x00n")
            values.append(number)
            continue
        key.append(token)
    return "\x1f".join(key), values


def walk_literals(statement) -> list | None:
    """Return the literal values of a parsed statement in tree order.

    Returns None when the tree holds a node this walk cannot rebuild, so a
    caller never caches a shape it could not substitute into.
    """
    found: list = []
    stack = [statement]
    while stack:
        item = stack.pop()
        if item is None or isinstance(item, _LITERAL_SCALARS):
            continue
        if type(item) is Literal:
            found.append(item.value)
            continue
        if isinstance(item, tuple):
            stack.extend(reversed(item))
            continue
        if isinstance(item, list):
            stack.extend(reversed(item))
            continue
        names = _shape_fields(item)
        if names is None:
            return None
        for name in reversed(names):
            stack.append(getattr(item, name))
    return found


def rebind_literals(statement, values: list):
    """Return ``statement`` with its literal values replaced in tree order.

    Only the path from the root to each literal is rebuilt, so a cached tree is
    mostly shared. Returns None when the tree does not hold exactly one literal
    per value, which means the shape key and the tree disagree.
    """
    if not values:
        return statement
    counter = [0]

    def walk(item):
        if item is None or isinstance(item, _LITERAL_SCALARS):
            return item, False
        if type(item) is Literal:
            if counter[0] >= len(values):
                raise _ShapeMismatch
            value = values[counter[0]]
            counter[0] += 1
            return Literal(value), True
        if isinstance(item, (tuple, list)):
            changed = False
            rebuilt = []
            for element in item:
                new, moved = walk(element)
                rebuilt.append(new)
                changed = changed or moved
            if not changed:
                return item, False
            return type(item)(rebuilt), True
        names = _shape_fields(item)
        if names is None:
            raise _ShapeMismatch
        changes = {}
        for name in names:
            new, moved = walk(getattr(item, name))
            if moved:
                changes[name] = new
        if not changes:
            return item, False
        return replace(item, **changes), True

    try:
        rebuilt, _ = walk(statement)
    except _ShapeMismatch:
        return None
    if counter[0] != len(values):
        return None
    return rebuilt


def _shape_fields(item) -> tuple[str, ...] | None:
    """Return a frozen node's field names, or None when it cannot be rebuilt."""
    node_type = type(item)
    names = _SHAPE_FIELDS.get(node_type)
    if names is None:
        parameters = getattr(node_type, "__dataclass_params__", None)
        if parameters is None or not parameters.frozen:
            _SHAPE_FIELDS[node_type] = ()
            return None
        names = tuple(entry.name for entry in fields(node_type))
        _SHAPE_FIELDS[node_type] = names
    return names or None


class _ShapeMismatch(Exception):
    pass


_LITERAL_SCALARS = (str, bytes, bool, int, float)


def tokenize(
    sql: str, dialect: str | Dialect | SqlAdapter | None = None
) -> list[Token]:
    adapter = resolve_sql_adapter(dialect)
    dialect = adapter.dialect
    tokens: list[Token] = []
    index = 0
    length = len(sql)
    param_index = 0
    hash_comments = dialect.hash_comments
    question_params = dialect.question_params
    identifier_quotes = dialect.identifier_quotes
    backslash_escapes = dialect.backslash_escapes
    at_params = adapter.supports_named_parameter("@")
    colon_params = adapter.supports_named_parameter(":")
    dollar_params = adapter.supports_named_parameter("$")
    keywords = KEYWORDS
    # Inside `arr[i:j]` a colon is a slice delimiter, never a parameter name.
    bracket_depth = 0
    while index < length:
        char = sql[index]
        if char.isspace():
            index += 1
            continue
        if char in COMMENT_STARTS:
            if char == "/" and sql.startswith("/*", index):
                close = sql.find("*/", index + 2)
                if close < 0:
                    raise SQLSyntaxError("unterminated block comment")
                index = close + 2
                continue
            if sql.startswith("--", index) or (char == "#" and hash_comments):
                newline = sql.find("\n", index)
                index = length if newline < 0 else newline + 1
                continue
        if char == "'":
            index += 1
            if not backslash_escapes:
                close = sql.find("'", index)
                if close < 0:
                    raise SQLSyntaxError("unterminated string literal")
                if close + 1 >= length or sql[close + 1] != "'":
                    tokens.append(Token("STRING", sql[index:close]))
                    index = close + 1
                    continue
            value = []
            while index < length:
                if backslash_escapes and sql[index] == "\\":
                    index += 1
                    if index >= length:
                        raise SQLSyntaxError("unterminated string literal")
                    escaped = sql[index]
                    if escaped in ("%", "_"):
                        value.append("\\" + escaped)
                    else:
                        value.append(_BACKSLASH_ESCAPES.get(escaped, escaped))
                    index += 1
                    continue
                if sql[index] == "'":
                    if index + 1 < length and sql[index + 1] == "'":
                        value.append("'")
                        index += 2
                        continue
                    index += 1
                    break
                value.append(sql[index])
                index += 1
            else:
                raise SQLSyntaxError("unterminated string literal")
            tokens.append(Token("STRING", "".join(value)))
            continue
        if char in identifier_quotes:
            quote = char
            index += 1
            value = []
            while index < length:
                if sql[index] == quote:
                    if index + 1 < length and sql[index + 1] == quote:
                        value.append(quote)
                        index += 2
                        continue
                    index += 1
                    break
                value.append(sql[index])
                index += 1
            else:
                raise SQLSyntaxError("unterminated quoted identifier")
            tokens.append(Token("IDENT", "".join(value), quoted=True))
            continue
        if char == "?" and not question_params:
            operator = "?&" if sql.startswith("?&", index) else "?|" if sql.startswith("?|", index) else "?"
            tokens.append(Token("OP", operator))
            index += len(operator)
            continue
        if char == "?" and question_params:
            start = index + 1
            index = start
            while index < length and sql[index].isdigit():
                index += 1
            if index > start:
                number = int(sql[start:index])
                if number < 1:
                    raise SQLSyntaxError("parameter index must be positive")
                param_index = max(param_index, number)
                tokens.append(Token("PARAM", str(number)))
            else:
                param_index += 1
                tokens.append(Token("PARAM", str(param_index)))
            continue
        if char == "$":
            start = index + 1
            index = start
            while index < length and sql[index].isdigit():
                index += 1
            if index > start:
                tokens.append(Token("PARAM", sql[start:index]))
                continue
            if dollar_params and index < length and (
                sql[index].isalpha() or sql[index] == "_"
            ):
                index += 1
                while index < length and (sql[index].isalnum() or sql[index] == "_"):
                    index += 1
                tokens.append(Token("NAMED_PARAM", sql[start:index]))
                continue
            raise SQLSyntaxError("expected a positional parameter after $")
        if char == "@" and at_params:
            start = index + 1
            index = start
            while index < length and (sql[index].isalnum() or sql[index] == "_"):
                index += 1
            if index == start:
                raise SQLSyntaxError("expected a named parameter after @")
            tokens.append(Token("NAMED_PARAM", sql[start:index]))
            continue
        if char == ":" and sql[index + 1:index + 2] == ":":
            tokens.append(Token("PUNCT", "::"))
            index += 2
            continue
        if char == "[":
            bracket_depth += 1
        elif char == "]" and bracket_depth:
            bracket_depth -= 1
        if char == ":" and colon_params and not bracket_depth:
            start = index + 1
            index = start
            while index < length and (sql[index].isalnum() or sql[index] == "_"):
                index += 1
            if index == start:
                raise SQLSyntaxError("expected a named parameter after :")
            tokens.append(Token("NAMED_PARAM", sql[start:index]))
            continue
        if char == ":" and bracket_depth:
            tokens.append(Token("PUNCT", ":"))
            index += 1
            continue
        if char.isdigit() or (
            char == "." and index + 1 < length and sql[index + 1].isdigit()
        ):
            start = index
            match = NUMBER_RUN.match(sql, index)
            index = match.end() if match is not None else index + 1
            if index < length and sql[index] in "eE":
                index += 1
                if index < length and sql[index] in "+-":
                    index += 1
                while index < length and sql[index].isdigit():
                    index += 1
            tokens.append(Token("NUMBER", sql[start:index]))
            continue
        if char.isalpha() or char == "_":
            start = index
            match = IDENT_RUN.match(sql, index)
            index = match.end() if match is not None else index + 1
            value = sql[start:index]
            upper = value.upper()
            if upper in keywords:
                tokens.append(Token("KEYWORD", upper))
            else:
                tokens.append(Token("IDENT", value))
            continue
        candidates = MULTI_CHAR_OPERATORS.get(char)
        if candidates is not None:
            for operator in candidates:
                if sql.startswith(operator, index):
                    tokens.append(Token("OP", operator))
                    index += len(operator)
                    break
            else:
                operator = None
            if operator is not None:
                continue
        if char in PUNCTUATION:
            tokens.append(Token("PUNCT", char))
            index += 1
            continue
        raise SQLSyntaxError(f"unexpected character {char!r}")
    tokens.append(Token("EOF", ""))
    return tokens


@dataclass(frozen=True)
class Star:
    qualifier: str | None = None
    # True for the parenthesised form, `(d).*`, which PostgreSQL reports as a
    # non-composite type rather than a missing FROM entry.
    composite: bool = False


@dataclass(frozen=True)
class Literal:
    value: object


@dataclass(frozen=True)
class DefaultValue:
    pass


@dataclass(frozen=True)
class TemporalDefault:
    """A column DEFAULT evaluated on every INSERT, not once at CREATE.

    Only the temporal forms are expressions here: ``NOW()``,
    ``CURRENT_TIMESTAMP`` and friends. ``name`` is the canonical temporal
    name the executor's clock answers (``current_timestamp``,
    ``current_date``, ``current_time``).
    """

    name: str


@dataclass(frozen=True)
class Param:
    name: int | str


@dataclass(frozen=True)
class VariableRef:
    name: str


@dataclass(frozen=True)
class ColumnRef:
    name: str


@dataclass(frozen=True)
class Binary:
    op: str
    left: object
    right: object
    escape: object | None = None


@dataclass(frozen=True)
class Unary:
    op: str
    operand: object


@dataclass(frozen=True)
class Function:
    name: str
    args: tuple
    distinct: bool = False
    filter: object | None = None
    separator: object | None = None
    order_by: tuple[OrderItem, ...] = ()
    # `percentile_cont(0.5) WITHIN GROUP (ORDER BY x)` puts the aggregate's
    # input order here, separately from the aggregate-local `order_by` that
    # `string_agg` and `array_agg` take inside their argument list.
    within_group: tuple[OrderItem, ...] = ()


@dataclass(frozen=True)
class Cast:
    expression: object
    data_type: str


@dataclass(frozen=True)
class Collate:
    expression: object
    name: str


@dataclass(frozen=True)
class WindowSpec:
    partition_by: tuple = ()
    order: tuple[OrderItem, ...] = ()
    frame: str | None = None
    # `OVER w` names a window declared in the query's `WINDOW` clause; the
    # parser resolves the reference so the executor never sees a name.
    name: str | None = None


@dataclass(frozen=True)
class Window:
    function: Function
    spec: WindowSpec


def _merge_window_spec(base: WindowSpec, ref: WindowSpec) -> WindowSpec:
    if ref.partition_by:
        raise SQLError(
            f'cannot override PARTITION BY clause of window "{ref.name}"',
            code="42P20",
        )
    if ref.order and base.order:
        raise SQLError(
            f'cannot override ORDER BY clause of window "{ref.name}"',
            code="42P20",
        )
    if ref.frame and base.frame:
        raise SQLError(
            f'cannot override frame clause of window "{ref.name}"',
            code="42P20",
        )
    return WindowSpec(
        base.partition_by, ref.order or base.order, ref.frame or base.frame
    )


def _contains_window(node) -> bool:
    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, Window):
            return True
        if isinstance(current, (tuple, list)):
            stack.extend(current)
        elif hasattr(current, "__dataclass_fields__"):
            stack.extend(
                getattr(current, name) for name in current.__dataclass_fields__
            )
    return False


def map_expression(node, transform):
    """Rebuild a parsed expression bottom-up, applying ``transform`` to each node."""
    if isinstance(node, tuple):
        return tuple(map_expression(item, transform) for item in node)
    if isinstance(node, list):
        return [map_expression(item, transform) for item in node]
    if hasattr(node, "__dataclass_fields__"):
        changes = {
            name: map_expression(getattr(node, name), transform)
            for name in node.__dataclass_fields__
            if isinstance(getattr(node, name), (tuple, list))
            or hasattr(getattr(node, name), "__dataclass_fields__")
        }
        if changes:
            node = replace(node, **changes)
    return transform(node)


@dataclass(frozen=True)
class ListExpr:
    values: tuple


@dataclass(frozen=True)
class TupleExpr:
    values: tuple


@dataclass(frozen=True)
class RowExpr:
    values: tuple


@dataclass(frozen=True)
class FieldAccess:
    row: object
    name: str


@dataclass(frozen=True)
class RowField:
    """One field of a row value, `UPDATE t SET (a, b) = <row>` after parsing.

    `width` is the column count the source row must have; a shorter or longer
    row is `42601`, reported against `column`.
    """

    row: object
    index: int
    width: int
    column: str


@dataclass(frozen=True)
class FieldStar:
    """`(expr).*`, expanded by the select-item parser."""

    row: object


@dataclass(frozen=True)
class CaseExpr:
    operand: object | None
    branches: tuple[tuple[object, object], ...]
    otherwise: object | None = None


@dataclass(frozen=True)
class SubqueryExpr:
    select: object


@dataclass(frozen=True)
class Exists:
    select: object


@dataclass(frozen=True)
class TableRef:
    name: str
    alias: str | None = None


@dataclass(frozen=True)
class SubqueryRef:
    select: object
    alias: str
    lateral: bool = False
    columns: tuple[str, ...] = ()


@dataclass(frozen=True)
class ArraySubscript:
    """`arr[i]` or the slice `arr[lower:upper]`; bounds stay unevaluated."""

    value: object
    lower: object | None
    upper: object | None
    is_slice: bool = False


@dataclass(frozen=True)
class AnyAll:
    """The right side of `x op ANY (array|subquery)`: the set, not the operator."""

    kind: str
    value: object


@dataclass(frozen=True)
class RowsFromRef:
    """`ROWS FROM (f(...), g(...))`: functions zipped row by row."""

    entries: tuple[object, ...]
    alias: str
    columns: tuple[str, ...] = ()
    ordinality: bool = False


@dataclass(frozen=True)
class FunctionColumn:
    """`a int` in the column definition list `AS x(a int, b text)`.

    PostgreSQL requires one for a function that returns `record`, and the
    declared type decides how each JSON field is read.
    """

    name: str
    data_type: str


@dataclass(frozen=True)
class TableFunctionRef:
    name: str
    args: tuple
    alias: str
    columns: tuple[str, ...] = ()
    ordinality: bool = False
    lateral: bool = False
    definitions: tuple[FunctionColumn, ...] = ()


@dataclass(frozen=True)
class JsonTableColumn:
    name: str
    data_type: str = "text"
    declared_type: str | None = None
    path: str | None = None
    kind: str = "value"
    on_empty: str = "null"
    on_error: str = "null"
    default_empty: object = None
    default_error: object = None


@dataclass(frozen=True)
class JsonTableNested:
    path: str
    columns: tuple


@dataclass(frozen=True)
class JsonTableRef:
    source: object
    path: str
    columns: tuple
    alias: str
    lateral: bool = False


@dataclass(frozen=True)
class Join:
    left: object
    right: object
    kind: str
    condition: object | None = None
    using: tuple[str, ...] = ()


@dataclass(frozen=True)
class CTE:
    name: str
    columns: tuple[str, ...] | None
    select: object
    recursive: bool = False


@dataclass(frozen=True)
class SelectItem:
    expression: object
    alias: str | None = None


@dataclass(frozen=True)
class OrderItem:
    expression: object
    descending: bool = False
    nulls: str | None = None


@dataclass(frozen=True)
class SetOp:
    operator: str
    select: object


@dataclass(frozen=True)
class GroupingConstruct:
    """One GROUP BY element: ROLLUP(...), CUBE(...), or GROUPING SETS (...)."""

    kind: str
    elements: tuple[tuple[object, ...], ...] = ()
    sets: tuple[tuple[object, ...], ...] = ()


@dataclass(frozen=True)
class SelectStatement:
    table: str | None
    items: tuple[SelectItem, ...]
    distinct: bool = False
    where: object | None = None
    order: tuple[OrderItem, ...] = ()
    limit: object | None = None
    offset: object | None = None
    group_by: tuple[object, ...] = ()
    having: object | None = None
    from_item: object | None = None
    ctes: tuple[CTE, ...] = ()
    distinct_on: tuple[object, ...] = ()
    set_ops: tuple[SetOp, ...] = ()
    # `VALUES (1, 'a'), (2, 'b')` is a query with no target list; each inner
    # tuple is one output row and the columns are named by the dialect.
    values: tuple[tuple[object, ...], ...] | None = None
    windows: tuple[tuple[str, WindowSpec], ...] = ()
    # `FOR UPDATE` and friends are row-locking hints; the store has one writer,
    # so the parser records the clause and the executor treats it as a no-op.
    locking: str | None = None
    locking_of: tuple[str, ...] = ()


@dataclass(frozen=True)
class InsertStatement:
    table: str
    columns: tuple[str, ...] | None
    rows: tuple[tuple, ...]
    returning: tuple[SelectItem, ...] | None = None
    replace_existing: bool = False
    on_conflict: str | None = None
    conflict_columns: tuple[str, ...] | None = None
    conflict_assignments: tuple[tuple[str, object], ...] = ()
    select: object | None = None
    default_values: bool = False


@dataclass(frozen=True)
class UpdateStatement:
    table: str
    assignments: tuple[tuple[str, object], ...]
    where: object | None = None
    returning: tuple[SelectItem, ...] | None = None
    from_item: object | None = None


@dataclass(frozen=True)
class DeleteStatement:
    table: str
    where: object | None = None
    returning: tuple[SelectItem, ...] | None = None
    using: tuple[object, ...] = ()


@dataclass(frozen=True)
class ForeignKeyDef:
    columns: tuple[str, ...]
    parent: str
    parent_columns: tuple[str, ...] = ()
    on_delete: str = "NO ACTION"
    on_update: str = "NO ACTION"
    name: str | None = None
    deferrable: bool = False
    initially: str = "IMMEDIATE"


@dataclass(frozen=True)
class ColumnDef:
    name: str
    data_type: str
    primary_key: bool = False
    not_null: bool = False
    autoincrement: bool = False
    references: ForeignKeyDef | None = None
    default: object = None
    has_default: bool = False


@dataclass(frozen=True)
class CreateTableStatement:
    table: str
    columns: tuple[ColumnDef, ...]
    if_not_exists: bool = False
    without_rowid: bool = False
    foreign_keys: tuple[ForeignKeyDef, ...] = ()
    temporary: bool = False


@dataclass(frozen=True)
class CreateViewStatement:
    name: str
    query: SelectStatement
    if_not_exists: bool = False
    temporary: bool = False
    sql: str = ""


@dataclass(frozen=True)
class DropViewStatement:
    name: str
    if_exists: bool = False


@dataclass(frozen=True)
class CreateTriggerStatement:
    name: str
    table: str
    timing: str
    event: str
    when: object | None
    body: object
    if_not_exists: bool = False
    temporary: bool = False
    sql: str = ""


@dataclass(frozen=True)
class DropTriggerStatement:
    name: str
    if_exists: bool = False


@dataclass(frozen=True)
class CreateIndexStatement:
    index: str
    table: str
    columns: tuple[str, ...]
    unique: bool = False
    if_not_exists: bool = False
    method: str | None = None


@dataclass(frozen=True)
class AlterTableStatement:
    table: str
    column: ColumnDef | None = None
    if_not_exists: bool = False
    action: str = "add_column"
    old_name: str | None = None
    new_name: str | None = None
    if_exists: bool = False


@dataclass(frozen=True)
class TruncateStatement:
    table: str


@dataclass(frozen=True)
class DropTableStatement:
    table: str
    if_exists: bool = False
    temporary: bool = False


@dataclass(frozen=True)
class DropIndexStatement:
    index: str
    table: str | None = None
    if_exists: bool = False


@dataclass(frozen=True)
class PragmaStatement:
    name: str
    table: str | None = None
    value: object | None = None
    setter: bool = False


@dataclass(frozen=True)
class ExplainStatement:
    statement: object
    analyze: bool = False
    verbose: bool = False
    format: str = "text"
    query_plan: bool = False


@dataclass(frozen=True)
class ShowStatement:
    name: str
    table: str | None = None
    pattern: str | None = None


@dataclass(frozen=True)
class SetStatement:
    name: str
    value: object | None = None


@dataclass(frozen=True)
class TransactionStatement:
    kind: str


@dataclass(frozen=True)
class SavepointStatement:
    action: str
    name: str


@dataclass(frozen=True)
class DiscardStatement:
    what: str


@dataclass(frozen=True)
class AttachStatement:
    path: object
    schema: str


@dataclass(frozen=True)
class DetachStatement:
    schema: str


PRAGMA_TARGETS = frozenset(
    ("foreign_key_list", "index_info", "index_list", "table_info", "table_xinfo")
)


class Parser:
    def __init__(
        self,
        tokens: list[Token],
        dialect: str | Dialect | SqlAdapter | None = None,
        source: str | None = None,
    ):
        self.tokens = tokens
        self.adapter = resolve_sql_adapter(dialect)
        self.dialect = self.adapter.dialect
        self.source = source
        self.index = 0
        self._depth = 0

    def peek(self, offset: int = 0) -> Token:
        tokens = self.tokens
        last = len(tokens) - 1
        index = self.index + offset
        return tokens[index] if index < last else tokens[last]

    def advance(self) -> Token:
        token = self.peek()
        self.index += 1
        return token

    def previous(self) -> Token:
        return self.tokens[max(0, self.index - 1)]

    def match(self, kind: str, value: str | None = None) -> Token | None:
        token = self.peek()
        if token.kind != kind:
            return None
        if value is not None and token.value != value:
            if token.value.upper() != value.upper():
                return None
        self.index += 1
        return token

    def match_keyword(self, value: str) -> bool:
        return self.match("KEYWORD", value) is not None

    def expect(self, kind: str, value: str | None = None) -> Token:
        token = self.match(kind, value)
        if token is None:
            found = self.peek()
            raise SQLSyntaxError(f"expected {value or kind}, found {found.value or found.kind}")
        return token

    def expect_keyword(self, value: str) -> Token:
        token = self.match("KEYWORD", value)
        if token is None:
            found = self.peek()
            raise SQLSyntaxError(f"expected {value}, found {found.value or found.kind}")
        return token

    def parse(self):
        statement = self._parse_statement()
        if self.peek().kind != "EOF":
            token = self.peek()
            raise SQLSyntaxError(f"unexpected trailing input: {token.value or token.kind}")
        return statement

    def _parse_statement(self):
        token = self.peek()
        if token.kind == "KEYWORD" and token.value == "WITH":
            return self.parse_with()
        if token.kind == "KEYWORD" and token.value == "SELECT":
            return self.parse_select()
        if token.kind == "KEYWORD" and token.value == "VALUES":
            return self.parse_values()
        if token.kind == "KEYWORD" and token.value in ("INSERT", "REPLACE"):
            return self.parse_insert()
        if token.kind == "KEYWORD" and token.value == "ALTER":
            return self.parse_alter()
        if token.kind == "KEYWORD" and token.value == "TRUNCATE":
            return self.parse_truncate()
        if token.kind == "KEYWORD" and token.value == "UPDATE":
            return self.parse_update()
        if token.kind == "KEYWORD" and token.value == "DELETE":
            return self.parse_delete()
        if token.kind == "KEYWORD" and token.value == "EXPLAIN":
            return self.parse_explain()
        if token.kind == "KEYWORD" and token.value == "SHOW":
            self.advance()
            if (
                self.dialect.show_tables
                and self.peek().value.upper() == "TABLES"
            ):
                self.advance()
                return ShowStatement("tables")
            if (
                self.peek().value.upper() in ("SESSION", "GLOBAL")
                and self.peek(1).value.upper() == "VARIABLES"
            ):
                self.advance()
            if self.peek().value.upper() == "VARIABLES":
                self.advance()
                return ShowStatement("variables", pattern=self.parse_show_pattern())
            if self.peek().value.upper() in ("COLUMNS", "FIELDS"):
                self.advance()
                if not (self.match_keyword("FROM") or self.match_keyword("IN")):
                    raise SQLSyntaxError("SHOW COLUMNS requires FROM")
                table = self.parse_identifier()
                return ShowStatement(
                    "columns", table=table, pattern=self.parse_show_pattern()
                )
            if self.peek().value.upper() in ("WARNINGS", "ERRORS"):
                name = self.advance().value.lower()
                return ShowStatement(name)
            name = self.parse_identifier()
            return ShowStatement(name)
        if token.kind == "KEYWORD" and token.value == "SET":
            self.advance()
            if self.match_keyword("ALL"):
                return SetStatement("all")
            if self.peek().value.upper() == "NAMES":
                self.advance()
                value = self.parse_expression()
                if self.match_keyword("COLLATE"):
                    self.parse_expression()
                return SetStatement("names", value)
            if self.peek().value.upper() == "CHARACTER":
                self.advance()
                self.match_keyword("SET")
                return SetStatement("character_set", self.parse_expression())
            if self.match("PUNCT", "@"):
                self.match("PUNCT", "@")
                return SetStatement(self.parse_variable_name(), self.parse_set_value())
            if self.peek().value.upper() == "TRANSACTION":
                self.advance()
                while self.peek().kind != "EOF":
                    self.advance()
                return SetStatement("transaction", None)
            if self.peek().value.upper() in ("SESSION", "LOCAL", "GLOBAL"):
                self.advance()
                if self.peek().value.upper() == "TRANSACTION":
                    self.advance()
                    while self.peek().kind != "EOF":
                        self.advance()
                    return SetStatement("transaction", None)
            name = self.parse_identifier()
            return SetStatement(name, self.parse_set_value())
        if token.kind == "KEYWORD" and token.value == "BEGIN":
            self.advance()
            self.match_keyword("WORK") or self.match_keyword("TRANSACTION")
            return TransactionStatement("BEGIN")
        if token.kind == "KEYWORD" and token.value == "START":
            self.advance()
            self.expect_keyword("TRANSACTION")
            return TransactionStatement("BEGIN")
        if token.kind == "KEYWORD" and token.value == "COMMIT":
            self.advance()
            self.match_keyword("WORK") or self.match_keyword("TRANSACTION")
            return TransactionStatement("COMMIT")
        if token.kind == "KEYWORD" and token.value == "ROLLBACK":
            self.advance()
            if self.match_keyword("TO"):
                self.match_keyword("SAVEPOINT")
                return SavepointStatement("rollback_to", self.parse_identifier())
            self.match_keyword("WORK") or self.match_keyword("TRANSACTION")
            return TransactionStatement("ROLLBACK")
        if token.kind == "KEYWORD" and token.value == "SAVEPOINT":
            self.advance()
            return SavepointStatement("savepoint", self.parse_identifier())
        if token.kind == "KEYWORD" and token.value == "RELEASE":
            self.advance()
            self.match_keyword("SAVEPOINT")
            return SavepointStatement("release", self.parse_identifier())
        if token.kind == "KEYWORD" and token.value == "DISCARD":
            self.advance()
            what = self.parse_identifier() if self.peek().kind != "EOF" else "ALL"
            return DiscardStatement(what)
        if token.kind == "KEYWORD" and token.value == "CREATE":
            return self.parse_create()
        if token.kind == "KEYWORD" and token.value == "DROP":
            return self.parse_drop()
        if token.kind == "KEYWORD" and token.value == "PRAGMA":
            return self.parse_pragma()
        if token.kind == "KEYWORD" and token.value == "ATTACH":
            return self.parse_attach()
        if token.kind == "KEYWORD" and token.value == "DETACH":
            return self.parse_detach()
        raise SQLSyntaxError(f"unsupported statement: {token.value or token.kind}")

    def parse_create(self):
        self.expect_keyword("CREATE")
        unique = self.match_keyword("UNIQUE")
        if self.match_keyword("INDEX"):
            return self.parse_create_index(unique)
        if unique:
            raise SQLSyntaxError("UNIQUE requires INDEX")
        temporary = self.match_keyword("TEMP") or self.match_keyword("TEMPORARY")
        if self.match_keyword("VIEW"):
            return self.parse_create_view(temporary)
        if self.match_keyword("TRIGGER"):
            return self.parse_create_trigger(temporary)
        if not self.match_keyword("TABLE"):
            if temporary:
                raise SQLSyntaxError("CREATE TEMPORARY requires VIEW or TRIGGER")
            raise SQLSyntaxError(
                "only CREATE TABLE, CREATE INDEX, CREATE VIEW, and CREATE TRIGGER are supported"
            )
        if temporary and not self.adapter.supports_temporary_table():
            raise self.adapter.unsupported("CREATE TEMPORARY TABLE")
        if not self.adapter.supports_create_table():
            raise SQLSyntaxError(
                f"CREATE TABLE is not supported by the {self.dialect.name} dialect"
            )
        if_not_exists = False
        if self.match_keyword("IF"):
            self.expect_keyword("NOT")
            self.expect_keyword("EXISTS")
            if_not_exists = True
        table = self.parse_identifier()
        self.expect("PUNCT", "(")
        columns = []
        table_keys = None
        foreign_keys = []
        while True:
            constraint_name = None
            if self.match_keyword("CONSTRAINT"):
                constraint_name = self.parse_identifier()
            if (
                self.peek().kind == "KEYWORD"
                and self.peek().value == "PRIMARY"
                and self.peek(1).kind == "KEYWORD"
                and self.peek(1).value == "KEY"
            ):
                self.advance()
                self.advance()
                self.expect("PUNCT", "(")
                names = []
                while True:
                    names.append(self.parse_identifier())
                    if not self.match("PUNCT", ","):
                        break
                self.expect("PUNCT", ")")
                if table_keys is not None:
                    raise SQLSyntaxError("table has more than one primary key")
                if len(set(name.lower() for name in names)) != len(names):
                    raise SQLSyntaxError("primary key has duplicate columns")
                table_keys = names
            elif self.match_keyword("FOREIGN"):
                self.expect_keyword("KEY")
                self.expect("PUNCT", "(")
                names = []
                while True:
                    names.append(self.parse_identifier())
                    if not self.match("PUNCT", ","):
                        break
                self.expect("PUNCT", ")")
                foreign_keys.append(
                    self.parse_references(tuple(names), constraint_name)
                )
            else:
                if constraint_name is not None:
                    raise SQLSyntaxError(
                        "CONSTRAINT must be followed by PRIMARY KEY or FOREIGN KEY"
                    )
                columns.append(self.parse_column_definition())
            if self.match("PUNCT", ","):
                continue
            self.expect("PUNCT", ")")
            break
        if not columns:
            raise SQLSyntaxError("CREATE TABLE needs at least one column")
        if table_keys is not None:
            if any(column.primary_key for column in columns):
                raise SQLSyntaxError("table has more than one primary key")
            for table_key in table_keys:
                found = False
                for index, column in enumerate(columns):
                    if column.name.lower() == table_key.lower():
                        columns[index] = replace(column, primary_key=True)
                        found = True
                        break
                if not found:
                    raise SQLSyntaxError(
                        f"primary key column does not exist: {table_key}"
                    )
        elif sum(column.primary_key for column in columns) > 1:
            raise SQLSyntaxError("table has more than one primary key")
        for column in columns:
            if column.references is not None:
                foreign_keys.append(column.references)
        without_rowid = False
        if self.match_keyword("WITHOUT"):
            self.expect_keyword("ROWID")
            if not self.adapter.supports_without_rowid():
                raise SQLSyntaxError(
                    f"WITHOUT ROWID is not supported by the {self.dialect.name} dialect"
                )
            without_rowid = True
        if self.dialect.name == "mysql":
            self.parse_mysql_table_options()
        self.match("PUNCT", ";")
        return CreateTableStatement(
            table,
            tuple(columns),
            if_not_exists,
            without_rowid,
            tuple(foreign_keys),
            temporary,
        )

    def parse_references(
        self,
        columns: tuple[str, ...],
        constraint_name: str | None = None,
    ) -> ForeignKeyDef:
        self.expect_keyword("REFERENCES")
        parent = self.parse_identifier()
        parent_columns: tuple[str, ...] = ()
        if self.match("PUNCT", "("):
            names = []
            while True:
                names.append(self.parse_identifier())
                if not self.match("PUNCT", ","):
                    break
            self.expect("PUNCT", ")")
            parent_columns = tuple(names)
        on_delete = "NO ACTION"
        on_update = "NO ACTION"
        while self.match_keyword("ON"):
            if self.match_keyword("DELETE"):
                event = "delete"
            elif self.match_keyword("UPDATE"):
                event = "update"
            else:
                found = self.peek()
                raise SQLSyntaxError(
                    f"expected DELETE or UPDATE, found {found.value or found.kind}"
                )
            action = self.parse_foreign_key_action()
            if event == "delete":
                on_delete = action
            else:
                on_update = action
        if self.match_keyword("MATCH"):
            self.parse_identifier()
        deferrable = False
        initially = "IMMEDIATE"
        if self.match_keyword("NOT"):
            self.expect_keyword("DEFERRABLE")
        elif self.match_keyword("DEFERRABLE"):
            deferrable = True
        if self.match_keyword("INITIALLY"):
            if self.match_keyword("DEFERRED"):
                initially = "DEFERRED"
            elif self.match_keyword("IMMEDIATE"):
                initially = "IMMEDIATE"
            else:
                token = self.peek()
                raise SQLSyntaxError(
                    "INITIALLY needs DEFERRED or IMMEDIATE, "
                    f"found {token.value or token.kind}"
                )
            if not deferrable:
                raise SQLSyntaxError("INITIALLY requires DEFERRABLE")
        return ForeignKeyDef(
            columns,
            parent,
            parent_columns,
            on_delete,
            on_update,
            constraint_name,
            deferrable,
            initially,
        )

    def parse_foreign_key_action(self) -> str:
        if self.match_keyword("CASCADE"):
            return "CASCADE"
        if self.match_keyword("RESTRICT"):
            return "RESTRICT"
        if self.match_keyword("SET"):
            if self.match_keyword("NULL"):
                return "SET NULL"
            if self.match_keyword("DEFAULT"):
                return "SET DEFAULT"
            found = self.peek()
            raise SQLSyntaxError(
                f"expected NULL or DEFAULT, found {found.value or found.kind}"
            )
        if self.match_keyword("NO"):
            self.expect_keyword("ACTION")
            return "NO ACTION"
        found = self.peek()
        raise SQLSyntaxError(
            f"unsupported foreign key action: {found.value or found.kind}"
        )

    def parse_create_view(self, temporary: bool) -> CreateViewStatement:
        if not self.adapter.supports_create_view():
            raise SQLSyntaxError(
                f"CREATE VIEW is not supported by the {self.dialect.name} dialect"
            )
        if_not_exists = False
        if self.match_keyword("IF"):
            self.expect_keyword("NOT")
            self.expect_keyword("EXISTS")
            if_not_exists = True
        name = self.parse_identifier()
        columns: tuple[str, ...] | None = None
        if self.match("PUNCT", "("):
            names = []
            while True:
                names.append(self.parse_identifier())
                if not self.match("PUNCT", ","):
                    break
            self.expect("PUNCT", ")")
            columns = tuple(names)
        self.expect_keyword("AS")
        if self.peek().kind == "KEYWORD" and self.peek().value == "WITH":
            query = self.parse_with()
        else:
            query = self.parse_select()
        if columns is not None:
            if len(columns) != len(query.items) or any(
                isinstance(item.expression, Star) for item in query.items
            ):
                raise SQLSyntaxError(
                    "view column lists need one alias per non-star select item"
                )
            query = replace(
                query,
                items=tuple(
                    replace(item, alias=column)
                    for item, column in zip(query.items, columns)
                ),
            )
        return CreateViewStatement(
            name,
            query,
            if_not_exists,
            temporary,
            self.source or "",
        )

    def parse_create_trigger(self, temporary: bool) -> CreateTriggerStatement:
        if not self.adapter.supports_create_trigger():
            raise SQLSyntaxError(
                f"CREATE TRIGGER is not supported by the {self.dialect.name} dialect"
            )
        if_not_exists = False
        if self.match_keyword("IF"):
            self.expect_keyword("NOT")
            self.expect_keyword("EXISTS")
            if_not_exists = True
        name = self.parse_identifier()
        timing = "before"
        if self.match_keyword("BEFORE"):
            timing = "before"
        elif self.match_keyword("AFTER"):
            timing = "after"
        elif self.match_keyword("INSTEAD"):
            self.expect_keyword("OF")
            raise SQLSyntaxError("INSTEAD OF triggers are not supported")
        if self.match_keyword("INSERT"):
            event = "insert"
        elif self.match_keyword("UPDATE"):
            if self.match_keyword("OF"):
                raise SQLSyntaxError("UPDATE OF triggers are not supported")
            event = "update"
        elif self.match_keyword("DELETE"):
            event = "delete"
        else:
            raise SQLSyntaxError(
                "CREATE TRIGGER needs INSERT, UPDATE, or DELETE"
            )
        self.expect_keyword("ON")
        table = self.parse_identifier()
        if self.match_keyword("FOR"):
            self.expect_keyword("EACH")
            if not self.match_keyword("ROW"):
                raise SQLSyntaxError("FOR EACH STATEMENT is not supported")
        when = None
        if self.match_keyword("WHEN"):
            when = self.parse_expression()
        self.expect_keyword("BEGIN")
        body = self._parse_statement()
        if not isinstance(
            body, (InsertStatement, UpdateStatement, DeleteStatement, SelectStatement)
        ):
            raise SQLSyntaxError(
                "trigger bodies support one INSERT, UPDATE, DELETE, or SELECT"
            )
        self.expect_keyword("END")
        self.match("PUNCT", ";")
        return CreateTriggerStatement(
            name,
            table,
            timing,
            event,
            when,
            body,
            if_not_exists,
            temporary,
            self.source or "",
        )

    def parse_create_index(self, unique: bool) -> CreateIndexStatement:
        if not self.adapter.supports_create_index():
            raise SQLSyntaxError(
                f"CREATE INDEX is not supported by the {self.dialect.name} dialect"
            )
        if self.match_keyword("CONCURRENTLY"):
            pass
        if_not_exists = False
        if self.match_keyword("IF"):
            self.expect_keyword("NOT")
            self.expect_keyword("EXISTS")
            if_not_exists = True
        index = self.parse_identifier()
        self.expect_keyword("ON")
        table = self.parse_identifier()
        method = None
        if self.match_keyword("USING"):
            method = self.parse_identifier()
        self.expect("PUNCT", "(")
        columns = []
        while True:
            columns.append(self.parse_identifier())
            if not self.match("PUNCT", ","):
                break
        self.expect("PUNCT", ")")
        if self.match_keyword("USING"):
            method = self.parse_identifier()
        self.match("PUNCT", ";")
        return CreateIndexStatement(
            index, table, tuple(columns), unique, if_not_exists, method
        )

    def parse_default_value(self):
        if self.match("PUNCT", "("):
            expression = self.parse_expression()
            self.expect("PUNCT", ")")
        else:
            expression = self.parse_unary()
        try:
            return self._literal_default(expression)
        except SQLSyntaxError:
            temporal = self._temporal_default(expression)
            if temporal is None:
                raise
            return temporal

    @staticmethod
    def _literal_default(expression):
        if isinstance(expression, Literal):
            return expression.value
        if (
            isinstance(expression, Unary)
            and expression.op in ("+", "-")
            and isinstance(expression.operand, Literal)
            and isinstance(expression.operand.value, (int, float))
        ):
            return (
                expression.operand.value
                if expression.op == "+"
                else -expression.operand.value
            )
        raise SQLSyntaxError(
            "only literal DEFAULT values and temporal defaults "
            "(NOW(), CURRENT_TIMESTAMP, CURRENT_DATE, CURRENT_TIME) are supported"
        )

    @staticmethod
    def _temporal_default(expression):
        if isinstance(expression, Function):
            if expression.args or expression.distinct or expression.filter:
                return None
            key = expression.name.lower()
        elif isinstance(expression, ColumnRef):
            key = expression.name.lower()
        else:
            return None
        name = _TEMPORAL_DEFAULT_NAMES.get(key)
        return TemporalDefault(name) if name is not None else None

    def parse_column_definition(self) -> ColumnDef:
        name = self.parse_identifier()
        data_type = self.parse_type_name()
        primary_key = False
        not_null = False
        autoincrement = False
        references = None
        constraint_name = None
        default = None
        has_default = False
        while not (
            self.peek().kind == "EOF"
            or (
                self.peek().kind == "PUNCT"
                and self.peek().value in (",", ")", ";")
            )
        ):
            if self.match_keyword("CONSTRAINT"):
                constraint_name = self.parse_identifier()
            elif self.match_keyword("PRIMARY"):
                self.expect_keyword("KEY")
                primary_key = True
            elif self.match_keyword("NOT"):
                self.expect_keyword("NULL")
                not_null = True
            elif self.match_keyword("AUTOINCREMENT") or self.match_keyword(
                "AUTO_INCREMENT"
            ):
                if not self.adapter.supports_autoincrement():
                    raise SQLSyntaxError(
                        f"AUTOINCREMENT is not supported by the {self.dialect.name} dialect"
                    )
                autoincrement = True
            elif self.match_keyword("DEFAULT"):
                if has_default:
                    raise SQLSyntaxError("column has more than one DEFAULT")
                default = self.parse_default_value()
                has_default = True
            elif self.peek().kind == "KEYWORD" and self.peek().value == "REFERENCES":
                references = self.parse_references(
                    (name,), constraint_name
                )
                constraint_name = None
            else:
                token = self.peek()
                raise SQLSyntaxError(
                    f"unsupported column constraint: {token.value or token.kind}"
                )
        return ColumnDef(
            name,
            data_type,
            primary_key,
            not_null,
            autoincrement,
            references,
            default,
            has_default,
        )

    def parse_mysql_table_options(self) -> None:
        known = {
            "ENGINE",
            "CHARSET",
            "COLLATE",
            "AUTO_INCREMENT",
            "COMMENT",
            "ROW_FORMAT",
        }
        while self.peek().kind != "EOF" and not (
            self.peek().kind == "PUNCT" and self.peek().value == ";"
        ):
            token = self.peek()
            if token.kind not in ("KEYWORD", "IDENT"):
                raise SQLSyntaxError(
                    f"unsupported table option: {token.value or token.kind}"
                )
            self.advance()
            key = token.value.upper()
            if key == "DEFAULT":
                continue
            if key == "CHARACTER":
                self.match_keyword("SET")
                key = "CHARSET"
            if key not in known:
                raise SQLSyntaxError(f"unsupported table option: {token.value}")
            self.match("PUNCT", "=")
            if self.peek().kind in ("IDENT", "KEYWORD", "NUMBER", "STRING"):
                self.advance()
            else:
                raise SQLSyntaxError(
                    f"table option {token.value} needs a value"
                )

    def parse_alter(self) -> AlterTableStatement:
        self.expect_keyword("ALTER")
        self.expect_keyword("TABLE")
        if not self.adapter.supports_alter_table():
            raise SQLSyntaxError(
                f"ALTER TABLE is not supported by the {self.dialect.name} dialect"
            )
        table = self.parse_identifier()
        if self.match_keyword("RENAME"):
            if self.match_keyword("TO"):
                new_name = self.parse_identifier()
                if "." in new_name:
                    raise SQLSyntaxError(
                        "new table name cannot be schema-qualified"
                    )
                self.match("PUNCT", ";")
                return AlterTableStatement(
                    table,
                    action="rename_table",
                    new_name=new_name,
                )
            self.match_keyword("COLUMN")
            old_name = self.parse_identifier()
            self.expect_keyword("TO")
            new_name = self.parse_identifier()
            if "." in old_name or "." in new_name:
                raise SQLSyntaxError("column names cannot be schema-qualified")
            self.match("PUNCT", ";")
            return AlterTableStatement(
                table,
                action="rename_column",
                old_name=old_name,
                new_name=new_name,
            )
        if self.match_keyword("DROP"):
            self.match_keyword("COLUMN")
            if_exists = False
            if self.match_keyword("IF"):
                self.expect_keyword("EXISTS")
                if_exists = True
            old_name = self.parse_identifier()
            self.match("PUNCT", ";")
            return AlterTableStatement(
                table,
                action="drop_column",
                old_name=old_name,
                if_exists=if_exists,
            )
        if not self.match_keyword("ADD"):
            raise SQLSyntaxError(
                "only ALTER TABLE ... ADD COLUMN, DROP COLUMN, or RENAME is supported"
            )
        self.match_keyword("COLUMN")
        if_not_exists = False
        if self.match_keyword("IF"):
            self.expect_keyword("NOT")
            self.expect_keyword("EXISTS")
            if_not_exists = True
        column = self.parse_column_definition()
        self.match("PUNCT", ";")
        return AlterTableStatement(table, column, if_not_exists)

    def parse_truncate(self) -> TruncateStatement:
        self.expect_keyword("TRUNCATE")
        if not self.adapter.supports_truncate():
            raise SQLSyntaxError(
                f"TRUNCATE is not supported by the {self.dialect.name} dialect"
            )
        self.match_keyword("TABLE")
        table = self.parse_identifier()
        self.match("PUNCT", ";")
        return TruncateStatement(table)

    def parse_attach(self) -> AttachStatement:
        self.expect_keyword("ATTACH")
        if not self.adapter.supports_attach_database():
            raise SQLSyntaxError(
                f"ATTACH DATABASE is not supported by the {self.dialect.name} dialect"
            )
        self.match_keyword("DATABASE")
        path = self.parse_expression()
        self.expect_keyword("AS")
        schema = self.parse_identifier()
        return AttachStatement(path, schema)

    def parse_detach(self) -> DetachStatement:
        self.expect_keyword("DETACH")
        if not self.adapter.supports_attach_database():
            raise SQLSyntaxError(
                f"DETACH DATABASE is not supported by the {self.dialect.name} dialect"
            )
        self.match_keyword("DATABASE")
        return DetachStatement(self.parse_identifier())

    def parse_pragma(self) -> PragmaStatement:
        self.expect_keyword("PRAGMA")
        if not self.adapter.supports_pragma():
            raise SQLSyntaxError(
                "PRAGMA is only supported by the sqlite dialect"
            )
        name = self.parse_identifier()
        if self.match("PUNCT", "="):
            if name.lower().split(".")[-1] in PRAGMA_TARGETS:
                return PragmaStatement(name, self.parse_pragma_target())
            value = self.parse_expression()
            if isinstance(value, ColumnRef):
                value = Literal(value.name)
            return PragmaStatement(name, value=value, setter=True)
        table = None
        if self.match("PUNCT", "("):
            table = self.parse_pragma_target()
            self.expect("PUNCT", ")")
        return PragmaStatement(name, table)

    def parse_pragma_target(self) -> str:
        token = self.peek()
        if token.kind == "STRING":
            self.advance()
            return token.value
        return self.parse_identifier()

    def parse_drop(self):
        self.expect_keyword("DROP")
        if self.match_keyword("INDEX"):
            if_exists = False
            if self.match_keyword("IF"):
                self.expect_keyword("EXISTS")
                if_exists = True
            index = self.parse_identifier()
            table = None
            if self.match_keyword("ON"):
                table = self.parse_identifier()
            self.match("PUNCT", ";")
            return DropIndexStatement(index, table, if_exists)
        if self.match_keyword("TRIGGER"):
            if not self.adapter.supports_create_trigger():
                raise SQLSyntaxError(
                    f"DROP TRIGGER is not supported by the {self.dialect.name} dialect"
                )
            if_exists = False
            if self.match_keyword("IF"):
                self.expect_keyword("EXISTS")
                if_exists = True
            return DropTriggerStatement(self.parse_identifier(), if_exists)
        if self.match_keyword("VIEW"):
            if not self.adapter.supports_create_view():
                raise SQLSyntaxError(
                    f"DROP VIEW is not supported by the {self.dialect.name} dialect"
                )
            if_exists = False
            if self.match_keyword("IF"):
                self.expect_keyword("EXISTS")
                if_exists = True
            return DropViewStatement(self.parse_identifier(), if_exists)
        temporary = False
        if (
            self.peek().kind == "KEYWORD"
            and self.peek().value in ("TEMP", "TEMPORARY")
        ):
            temporary = True
            self.advance()
        if not self.match_keyword("TABLE"):
            if temporary:
                raise SQLSyntaxError("DROP TEMPORARY requires VIEW or TRIGGER")
            raise SQLSyntaxError("only DROP TABLE and DROP VIEW are supported")
        if temporary and not self.adapter.supports_drop_temporary_table():
            raise self.adapter.unsupported("DROP TEMPORARY TABLE")
        if not self.adapter.supports_drop_table():
            raise SQLSyntaxError(
                "DROP TABLE is only supported by the sqlite dialect"
            )
        if_exists = False
        if self.match_keyword("IF"):
            self.expect_keyword("EXISTS")
            if_exists = True
        return DropTableStatement(self.parse_identifier(), if_exists, temporary)

    def parse_type_name(self) -> str:
        token = self.advance()
        if token.kind not in ("IDENT", "KEYWORD"):
            raise SQLSyntaxError(
                f"expected a column type, found {token.value or token.kind}"
            )
        raw = token.value
        name = token.value.lower()
        if (
            name == "double"
            and self.peek().kind in ("IDENT", "KEYWORD")
            and self.peek().value.upper() == "PRECISION"
        ):
            precision = self.advance()
            raw = f"{raw} {precision.value}"
            name = "double precision"
        elif (
            name in ("character", "char", "bit")
            and self.peek().kind in ("IDENT", "KEYWORD")
            and self.peek().value.upper() == "VARYING"
        ):
            varying = self.advance()
            raw = f"{raw} {varying.value}"
            name = f"{name} varying"
        if self.match("PUNCT", "("):
            depth = 1
            raw += "("
            while depth:
                token = self.advance()
                if token.kind == "EOF":
                    raise SQLSyntaxError("unterminated column type")
                raw += token.value
                if token.kind == "PUNCT" and token.value == "(":
                    depth += 1
                elif token.kind == "PUNCT" and token.value == ")":
                    depth -= 1
        # `timestamp [without|with] time zone`, after any precision modifier.
        for suffix in (("with", "time", "zone"), ("without", "time", "zone")):
            if all(
                self.peek(index).kind in ("IDENT", "KEYWORD")
                and self.peek(index).value.upper() == word.upper()
                for index, word in enumerate(suffix)
            ):
                for _ in suffix:
                    raw = f"{raw} {self.advance().value}"
                break
        return raw

    def parse_explain(self) -> ExplainStatement:
        self.expect_keyword("EXPLAIN")
        query_plan = False
        if self.match_keyword("QUERY"):
            self.expect_keyword("PLAN")
            if not self.adapter.supports_explain_query_plan():
                raise SQLSyntaxError(
                    "EXPLAIN QUERY PLAN is only supported by the sqlite dialect"
                )
            query_plan = True
        analyze = self.match_keyword("ANALYZE")
        verbose = self.match_keyword("VERBOSE")
        output_format = "text"
        if self.match("PUNCT", "("):
            while True:
                key = self.parse_identifier().lower()
                if key == "analyze":
                    analyze = True
                elif key == "verbose":
                    verbose = True
                elif key == "format":
                    value = self.parse_identifier().lower()
                    if value not in ("json", "text"):
                        raise SQLSyntaxError(f"unsupported EXPLAIN format: {value}")
                    output_format = value
                else:
                    raise SQLSyntaxError(f"unsupported EXPLAIN option: {key}")
                if not self.match("PUNCT", ","):
                    break
            self.expect("PUNCT", ")")
        statement = self._parse_statement()
        return ExplainStatement(
            statement, analyze, verbose, output_format, query_plan
        )

    def parse_with(self) -> SelectStatement:
        self.expect_keyword("WITH")
        recursive = self.match_keyword("RECURSIVE")
        ctes = []
        names = set()
        while True:
            name = self.parse_identifier()
            if name.lower() in names:
                raise SQLSyntaxError(f"WITH query name {name!r} specified more than once")
            names.add(name.lower())
            columns = None
            if self.match("PUNCT", "("):
                names_list = []
                if not self.match("PUNCT", ")"):
                    while True:
                        names_list.append(self.parse_identifier())
                        if not self.match("PUNCT", ","):
                            break
                    self.expect("PUNCT", ")")
                columns = tuple(names_list)
            self.expect_keyword("AS")
            self.expect("PUNCT", "(")
            select = self._parse_statement()
            self.expect("PUNCT", ")")
            if not isinstance(select, SelectStatement):
                raise SQLSyntaxError("WITH is only supported for SELECT")
            ctes.append(CTE(name, columns, select, recursive))
            if not self.match("PUNCT", ","):
                break
        statement = self._parse_statement()
        if not isinstance(statement, SelectStatement):
            raise SQLSyntaxError("WITH is only supported for SELECT")
        return replace(statement, ctes=tuple(ctes))

    def parse_insert(self) -> InsertStatement:
        replace_existing = False
        on_conflict = None
        if self.match_keyword("REPLACE"):
            if not self.adapter.supports_replace_into():
                raise SQLSyntaxError(
                    f"REPLACE INTO is not supported by the {self.dialect.name} dialect"
                )
            replace_existing = True
            self.match_keyword("INTO")
        else:
            self.expect_keyword("INSERT")
            if self.match_keyword("IGNORE"):
                if not self.adapter.supports_insert_ignore():
                    raise SQLSyntaxError(
                        f"INSERT IGNORE is not supported by the {self.dialect.name} dialect"
                    )
                on_conflict = "nothing"
            elif self.match_keyword("OR"):
                if not self.adapter.supports_insert_or():
                    raise SQLSyntaxError(
                        "INSERT OR is only supported by the sqlite dialect"
                    )
                if self.match_keyword("REPLACE"):
                    replace_existing = True
                elif self.match_keyword("IGNORE"):
                    on_conflict = "nothing"
                else:
                    raise SQLSyntaxError("INSERT OR requires REPLACE or IGNORE")
            self.expect_keyword("INTO")
        table = self.parse_identifier()
        columns = None
        if self.match("PUNCT", "("):
            names = []
            if not self.match("PUNCT", ")"):
                while True:
                    names.append(self.parse_identifier())
                    if not self.match("PUNCT", ","):
                        break
                self.expect("PUNCT", ")")
            columns = tuple(names)
        rows = []
        select = None
        default_values = False
        if self.match_keyword("DEFAULT"):
            self.expect_keyword("VALUES")
            default_values = True
        elif self.match_keyword("VALUES"):
            while True:
                self.expect("PUNCT", "(")
                values = []
                if not self.match("PUNCT", ")"):
                    while True:
                        literal = self._bare_literal()
                        values.append(
                            literal
                            if literal is not None
                            else self.parse_expression()
                        )
                        if not self.match("PUNCT", ","):
                            break
                    self.expect("PUNCT", ")")
                rows.append(tuple(values))
                if not self.match("PUNCT", ","):
                    break
        else:
            token = self.peek()
            if token.kind == "KEYWORD" and token.value in ("SELECT", "WITH"):
                select = self._parse_statement()
                if not isinstance(select, SelectStatement):
                    raise SQLSyntaxError("INSERT ... SELECT needs a SELECT query")
            else:
                raise SQLSyntaxError("expected VALUES or SELECT after INSERT")
        conflict_columns = None
        conflict_assignments = ()
        if self.match_keyword("ON"):
            if self.match_keyword("CONFLICT"):
                if not self.adapter.supports_on_conflict():
                    raise SQLSyntaxError(
                        f"ON CONFLICT is not supported by the {self.dialect.name} dialect"
                    )
                if self.match("PUNCT", "("):
                    names = []
                    while True:
                        names.append(self.parse_identifier())
                        if not self.match("PUNCT", ","):
                            break
                    self.expect("PUNCT", ")")
                    conflict_columns = tuple(names)
                self.expect_keyword("DO")
                if self.match_keyword("NOTHING"):
                    on_conflict = "nothing"
                elif self.match_keyword("UPDATE"):
                    self.expect_keyword("SET")
                    assignments = []
                    while True:
                        if (
                            self.peek().kind == "PUNCT"
                            and self.peek().value == "("
                        ):
                            assignments.extend(self._parse_row_assignment())
                        else:
                            name = self.parse_identifier()
                            self.expect("PUNCT", "=")
                            assignments.append((name, self.parse_expression()))
                        if not self.match("PUNCT", ","):
                            break
                    conflict_assignments = tuple(assignments)
                    on_conflict = "update"
                else:
                    raise SQLSyntaxError(
                        "ON CONFLICT requires DO NOTHING or DO UPDATE"
                    )
            elif self.match_keyword("DUPLICATE"):
                if not self.adapter.supports_on_duplicate_key_update():
                    raise SQLSyntaxError(
                        f"ON DUPLICATE KEY UPDATE is not supported by the {self.dialect.name} dialect"
                    )
                self.expect_keyword("KEY")
                self.expect_keyword("UPDATE")
                assignments = []
                while True:
                    name = self.parse_identifier()
                    self.expect("PUNCT", "=")
                    assignments.append((name, self.parse_expression()))
                    if not self.match("PUNCT", ","):
                        break
                conflict_assignments = tuple(assignments)
                on_conflict = "update"
            else:
                raise SQLSyntaxError("ON must be followed by CONFLICT or DUPLICATE KEY")
        returning = self.parse_returning()
        self.match("PUNCT", ";")
        return InsertStatement(
            table,
            columns,
            tuple(rows),
            returning,
            replace_existing,
            on_conflict,
            conflict_columns,
            conflict_assignments,
            select,
            default_values,
        )

    def _parse_row_assignment(self) -> list[tuple[str, RowField]]:
        """Parse `(a, b) = <expression>` into one field assignment per column."""
        self.expect("PUNCT", "(")
        names = [self.parse_identifier()]
        while self.match("PUNCT", ","):
            names.append(self.parse_identifier())
        self.expect("PUNCT", ")")
        if not self.dialect.row_assignment:
            raise SQLSyntaxError(
                f"multiple-column assignment is not supported by the "
                f"{self.dialect.name} dialect"
            )
        self.expect("PUNCT", "=")
        source = self.parse_expression()
        width = len(names)
        return [
            (name, RowField(source, index, width, name))
            for index, name in enumerate(names)
        ]

    def parse_update(self) -> UpdateStatement:
        self.expect_keyword("UPDATE")
        table = self.parse_identifier()
        self.expect_keyword("SET")
        assignments = []
        while True:
            if self.peek().kind == "PUNCT" and self.peek().value == "(":
                assignments.extend(self._parse_row_assignment())
            else:
                name = self.parse_identifier()
                self.expect("PUNCT", "=")
                assignments.append((name, self.parse_expression()))
            if not self.match("PUNCT", ","):
                break
        from_item = None
        if self.match_keyword("FROM"):
            if self.dialect.name == "mysql":
                raise SQLSyntaxError("UPDATE ... FROM is not supported by the mysql dialect")
            items = [self.parse_from_item()]
            while self.match("PUNCT", ","):
                items.append(self.parse_from_item())
            from_item = items[0]
            for item in items[1:]:
                from_item = Join(from_item, item, "cross")
        where = None
        if self.match_keyword("WHERE"):
            where = self.parse_expression()
        returning = self.parse_returning()
        self.match("PUNCT", ";")
        return UpdateStatement(
            table, tuple(assignments), where, returning, from_item
        )

    def parse_delete(self) -> DeleteStatement:
        self.expect_keyword("DELETE")
        self.expect_keyword("FROM")
        table = self.parse_identifier()
        using = ()
        if self.match_keyword("USING"):
            if self.dialect.name != "postgres":
                raise SQLSyntaxError("DELETE ... USING is not supported by this dialect")
            items = [self.parse_from_item()]
            while self.match("PUNCT", ","):
                items.append(self.parse_from_item())
            using = tuple(items)
        where = None
        if self.match_keyword("WHERE"):
            where = self.parse_expression()
        returning = self.parse_returning()
        self.match("PUNCT", ";")
        return DeleteStatement(table, where, returning, using)

    def parse_returning(self):
        if not self.match_keyword("RETURNING"):
            return None
        if not self.dialect.returning:
            raise SQLSyntaxError(
                f"RETURNING is not supported by the {self.dialect.name} dialect"
            )
        return tuple(self.parse_select_items())

    def parse_show_pattern(self) -> str | None:
        if not self.match_keyword("LIKE"):
            return None
        value = self.parse_expression()
        if not isinstance(value, Literal) or not isinstance(value.value, str):
            raise SQLSyntaxError("SHOW ... LIKE requires a string literal")
        return value.value

    def parse_variable_name(self) -> str:
        parts = [self.parse_identifier()]
        while self.match("PUNCT", "."):
            parts.append(self.parse_identifier())
        return ".".join(parts)

    def parse_set_value(self):
        if self.match("PUNCT", "=") or self.match_keyword("TO"):
            return self.parse_expression()
        return None

    def parse_values(self, core_only: bool = False) -> SelectStatement:
        """Parse `VALUES (...), (...)` as a query with generated column names."""
        self.expect_keyword("VALUES")
        rows: list[tuple[object, ...]] = []
        width = None
        while True:
            if self.dialect.values_rows == "row":
                if not self.match_keyword("ROW"):
                    raise SQLSyntaxError("VALUES rows must be written ROW(...)")
            self.expect("PUNCT", "(")
            if self.match("PUNCT", ")"):
                raise SQLSyntaxError("VALUES row must have at least one column")
            row = []
            while True:
                row.append(self.parse_expression())
                if not self.match("PUNCT", ","):
                    break
            self.expect("PUNCT", ")")
            if width is None:
                width = len(row)
            elif len(row) != width:
                raise SQLSyntaxError("VALUES lists must all be the same length")
            rows.append(tuple(row))
            if not self.match("PUNCT", ","):
                break
        statement = SelectStatement(table=None, items=(), values=tuple(rows))
        if core_only:
            return statement
        statement = self._parse_intersect_chain(statement)
        while True:
            if self.match_keyword("UNION"):
                operator = "union"
            elif self.match_keyword("EXCEPT"):
                operator = "except"
            else:
                break
            if self.match_keyword("ALL"):
                operator += " all"
            right = self._parse_intersect_chain(self._parse_set_operand())
            statement = replace(
                statement, set_ops=statement.set_ops + (SetOp(operator, right),)
            )
        order = self.parse_order_items()
        limit, offset = self._parse_limit_offset()
        locking = self.parse_locking_clause()
        self.match("PUNCT", ";")
        return self.resolve_window_names(
            replace(
                statement,
                order=order,
                limit=limit,
                offset=offset,
                locking=locking,
                locking_of=self._locking_tables,
            )
        )

    def _parse_limit_offset(self):
        """Parse the paging clauses: `LIMIT`, `OFFSET`, and `FETCH`."""
        limit = None
        offset = None
        if self.match_keyword("LIMIT"):
            if self.match_keyword("ALL"):
                if not self.dialect.limit_all:
                    raise SQLSyntaxError(
                        f"LIMIT ALL is not supported by the {self.dialect.name} dialect"
                    )
            else:
                first = self.parse_expression()
                if self.dialect.limit_offset_comma and self.match("PUNCT", ","):
                    offset = first
                    limit = self.parse_expression()
                else:
                    limit = first
        if self.match_keyword("OFFSET"):
            offset = self.parse_expression()
            if self.dialect.fetch_clause:
                self._parse_rows_keyword("OFFSET", required=False)
                if self.match_keyword("LIMIT"):
                    limit = self.parse_expression()
        if self.match_word("FETCH"):
            if not self.dialect.fetch_clause:
                raise SQLSyntaxError(
                    f"FETCH is not supported by the {self.dialect.name} dialect"
                )
            if not (self.match_word("FIRST") or self.match_word("NEXT")):
                raise SQLSyntaxError("expected FIRST or NEXT after FETCH")
            if self.match_keyword("ALL"):
                limit = None
            else:
                token = self.peek()
                rows_word = token.kind in ("KEYWORD", "IDENT") and (
                    token.value == "ROW" or token.value == "ROWS"
                )
                if token.kind == "EOF":
                    raise SQLSyntaxError("expected a row count after FETCH")
                limit = Literal(1) if rows_word else self.parse_expression()
            self._parse_rows_keyword("FETCH")
            if self.match_word("WITH"):
                self.expect_word("TIES")
                raise SQLError("FETCH ... WITH TIES is not supported", "0A000")
            self.expect_word("ONLY")
        return limit, offset

    def _parse_rows_keyword(self, clause: str, required: bool = True) -> None:
        if self.match_word("ROW") or self.match_word("ROWS"):
            return
        if required:
            raise SQLSyntaxError(f"expected ROW or ROWS in the {clause} clause")

    def parse_select(self) -> SelectStatement:
        statement = self._parse_intersect_chain(self.parse_select_core())
        while True:
            if self.match_keyword("UNION"):
                operator = "union"
            elif self.match_keyword("EXCEPT"):
                operator = "except"
            else:
                break
            if self.match_keyword("ALL"):
                operator += " all"
            right = self._parse_intersect_chain(self._parse_set_operand())
            statement = replace(
                statement, set_ops=statement.set_ops + (SetOp(operator, right),)
            )
        order = self.parse_order_items()
        limit, offset = self._parse_limit_offset()
        locking = self.parse_locking_clause()
        self.match("PUNCT", ";")
        return self.resolve_window_names(
            replace(
                statement,
                order=order,
                limit=limit,
                offset=offset,
                locking=locking,
                locking_of=self._locking_tables,
            )
        )

    def _parse_intersect_chain(self, statement: SelectStatement) -> SelectStatement:
        while self.match_keyword("INTERSECT"):
            operator = "intersect"
            if self.match_keyword("ALL"):
                operator += " all"
            right = self._parse_set_operand()
            statement = replace(
                statement, set_ops=statement.set_ops + (SetOp(operator, right),)
            )
        return statement

    def _parse_set_operand(self) -> SelectStatement:
        if self.match("PUNCT", "("):
            statement = self._parse_statement()
            if not isinstance(statement, SelectStatement):
                raise SQLSyntaxError("set operation operand must be a SELECT")
            self.expect("PUNCT", ")")
            return statement
        if (
            self.peek().kind == "KEYWORD"
            and self.peek().value == "VALUES"
        ):
            return self.parse_values(core_only=True)
        return self.parse_select_core()

    def parse_locking_clause(self) -> str | None:
        self._locking_tables: tuple[str, ...] = ()
        if self.peek().value.upper() != "FOR":
            return None
        if not self.adapter.supports_locking_clause():
            raise self.adapter.unsupported("FOR UPDATE")
        self.advance()
        if self.match_word("NO"):
            self.expect_word("KEY")
            strength = "no key update"
            self.expect_word("UPDATE")
        elif self.match_word("KEY"):
            self.expect_word("SHARE")
            strength = "key share"
        elif self.match_word("SHARE"):
            strength = "share"
        elif self.match_word("UPDATE"):
            strength = "update"
        else:
            raise SQLSyntaxError("FOR needs UPDATE, SHARE, NO KEY UPDATE, or KEY SHARE")
        if strength in ("no key update", "key share") and not self.adapter.supports_locking_of():
            raise self.adapter.unsupported(f"FOR {strength.upper()}")
        tables: list[str] = []
        if self.match_word("OF"):
            if not self.adapter.supports_locking_of():
                raise self.adapter.unsupported("FOR ... OF")
            while True:
                tables.append(self.parse_identifier())
                if not self.match("PUNCT", ","):
                    break
            strength += " of"
        if self.match_word("NOWAIT"):
            strength += " nowait"
        elif self.match_word("SKIP"):
            self.expect_word("LOCKED")
            strength += " skip locked"
        self._locking_tables = tuple(tables)
        return strength

    def parse_group_by(self) -> tuple[object, ...]:
        if not self.match_keyword("GROUP"):
            return ()
        self.expect_keyword("BY")
        items: list[object] = []
        while True:
            items.append(self.parse_group_item())
            if not self.match("PUNCT", ","):
                break
        if self.match_word("WITH"):
            if not self.adapter.supports_with_rollup():
                raise self.adapter.unsupported("GROUP BY ... WITH ROLLUP")
            self.expect_word("ROLLUP")
            if any(isinstance(item, GroupingConstruct) for item in items):
                raise SQLSyntaxError(
                    "WITH ROLLUP cannot be combined with a grouping construct"
                )
            return (GroupingConstruct("rollup", tuple((item,) for item in items)),)
        return tuple(items)

    def parse_group_item(self) -> object:
        word = self.peek().value.upper()
        if (
            word == "GROUPING"
            and self.peek(1).value.upper() == "SETS"
            and self.peek(2).kind == "PUNCT"
            and self.peek(2).value == "("
        ):
            self._require_grouping_sets("GROUPING SETS")
            self.advance()
            self.advance()
            self.expect("PUNCT", "(")
            sets = []
            if not self.match("PUNCT", ")"):
                while True:
                    sets.append(self.parse_group_element(required=True))
                    if not self.match("PUNCT", ","):
                        break
                self.expect("PUNCT", ")")
            return GroupingConstruct("sets", (), tuple(sets))
        if self.peek(1).kind == "PUNCT" and self.peek(1).value == "(":
            if word in ("ROLLUP", "CUBE"):
                self._require_grouping_sets(word)
                self.advance()
                self.expect("PUNCT", "(")
                elements = []
                while True:
                    elements.append(self.parse_group_element())
                    if not self.match("PUNCT", ","):
                        break
                self.expect("PUNCT", ")")
                return GroupingConstruct(word.lower(), tuple(elements))
        return self.parse_expression()

    def _require_grouping_sets(self, word: str) -> None:
        if not self.adapter.supports_grouping_sets():
            raise self.adapter.unsupported(f"GROUP BY {word}")

    def parse_group_element(self, required: bool = False) -> tuple:
        if self.peek().kind == "PUNCT" and self.peek().value == "(":
            self.advance()
            members = []
            if not self.match("PUNCT", ")"):
                while True:
                    members.append(self.parse_expression())
                    if not self.match("PUNCT", ","):
                        break
                self.expect("PUNCT", ")")
            return tuple(members)
        if required:
            raise SQLSyntaxError("grouping set members must be parenthesised")
        return (self.parse_expression(),)

    def parse_select_core(self) -> SelectStatement:
        self.expect_keyword("SELECT")
        distinct = self.match_keyword("DISTINCT")
        distinct_on: tuple[object, ...] = ()
        if distinct and self.match_keyword("ON"):
            if not self.adapter.supports_distinct_on():
                raise SQLSyntaxError(
                    f"DISTINCT ON is not supported by the {self.dialect.name} dialect"
                )
            self.expect("PUNCT", "(")
            values = []
            while True:
                values.append(self.parse_expression())
                if not self.match("PUNCT", ","):
                    break
            self.expect("PUNCT", ")")
            distinct_on = tuple(values)
            distinct = False
        if self.match_keyword("ALL"):
            pass
        items = self.parse_select_items()
        table = None
        from_item = None
        if self.match_keyword("FROM"):
            from_items = [self.parse_from_item()]
            while self.match("PUNCT", ","):
                from_items.append(self.parse_from_item())
            from_item = from_items[0]
            for item in from_items[1:]:
                from_item = Join(from_item, item, "cross")
            if isinstance(from_item, TableRef):
                table = from_item.name
        where = None
        if self.match_keyword("WHERE"):
            where = self.parse_expression()
        group_by = self.parse_group_by()
        having = None
        if self.match_keyword("HAVING"):
            having = self.parse_expression()
        windows = self.parse_window_clause()
        return SelectStatement(
            table,
            tuple(items),
            distinct,
            where,
            (),
            None,
            None,
            group_by,
            having,
            from_item,
            (),
            distinct_on,
            (),
            None,
            windows,
        )

    def parse_order_items(self) -> tuple[OrderItem, ...]:
        if not self.match_keyword("ORDER"):
            return ()
        self.expect_keyword("BY")
        order = []
        while True:
            expression = self.parse_expression()
            descending = False
            if self.match_keyword("DESC"):
                descending = True
            else:
                self.match_keyword("ASC")
            nulls = None
            if (
                self.peek().kind in ("IDENT", "KEYWORD")
                and self.peek().value.upper() == "NULLS"
            ):
                self.advance()
                token = self.peek()
                if (
                    token.kind not in ("IDENT", "KEYWORD")
                    or token.value.upper() not in ("FIRST", "LAST")
                ):
                    raise SQLSyntaxError("NULLS needs FIRST or LAST")
                nulls = token.value.lower()
                self.advance()
                if self.dialect.name == "mysql":
                    raise SQLSyntaxError(
                        "NULLS FIRST/LAST is not supported by the mysql dialect"
                    )
            order.append(OrderItem(expression, descending, nulls))
            if not self.match("PUNCT", ","):
                break
        return tuple(order)

    def parse_from_item(self):
        left = self.parse_relation_factor()
        while True:
            if self.match_keyword("CROSS"):
                self.expect_keyword("JOIN")
                kind = "cross"
            elif self.match_keyword("INNER"):
                self.expect_keyword("JOIN")
                kind = "inner"
            elif self.match_keyword("JOIN"):
                kind = "inner"
            elif self.match_keyword("LEFT"):
                self.match_keyword("OUTER")
                self.expect_keyword("JOIN")
                kind = "left"
            elif self.match_keyword("RIGHT"):
                self.match_keyword("OUTER")
                self.expect_keyword("JOIN")
                kind = "right"
            elif self.match_keyword("FULL"):
                self.match_keyword("OUTER")
                self.expect_keyword("JOIN")
                kind = "full"
            else:
                break
            right = self.parse_relation_factor()
            condition = None
            using: tuple[str, ...] = ()
            if kind != "cross":
                if self.match_keyword("ON"):
                    condition = self.parse_expression()
                elif self.match_keyword("USING"):
                    self.expect("PUNCT", "(")
                    names = []
                    while True:
                        names.append(self.parse_identifier())
                        if not self.match("PUNCT", ","):
                            break
                    self.expect("PUNCT", ")")
                    using = tuple(names)
                else:
                    raise SQLSyntaxError("JOIN requires ON or USING")
            left = Join(left, right, kind, condition, using)
        return left

    def parse_relation_factor(self):
        lateral = self.match_keyword("LATERAL")
        if lateral and self.dialect.name not in ("postgres", "mysql"):
            raise SQLSyntaxError(
                f"LATERAL is not supported by the {self.dialect.name} dialect"
            )
        if (
            self.peek().kind == "KEYWORD"
            and self.peek().value == "ROWS"
            and self.peek(1).value == "FROM"
        ):
            return self.parse_rows_from(lateral)
        if self.match("PUNCT", "("):
            select = self._parse_statement()
            if not isinstance(select, SelectStatement):
                raise SQLSyntaxError("subquery in FROM must be a SELECT")
            self.expect("PUNCT", ")")
            alias = self.parse_relation_alias(required=True)
            return SubqueryRef(select, alias, lateral, self._parse_alias_columns())

        if self.peek().kind in ("IDENT", "KEYWORD") and self.peek(1).value == "(":
            name = self.parse_identifier()
            if name.lower().split(".")[-1] == "json_table":
                if self.dialect.name != "mysql":
                    raise SQLSyntaxError(
                        "JSON_TABLE is only supported by the mysql dialect"
                    )
                return self.parse_json_table(lateral)
            if self.dialect.name != "postgres":
                raise SQLSyntaxError(
                    "table functions are not supported by the "
                    f"{self.dialect.name} dialect"
                )
            self.expect("PUNCT", "(")
            args = []
            if not self.match("PUNCT", ")"):
                while True:
                    args.append(self.parse_expression())
                    if not self.match("PUNCT", ","):
                        break
                self.expect("PUNCT", ")")
            ordinality = False
            if self.match_keyword("WITH"):
                if not (
                    self.match("KEYWORD", "ORDINALITY")
                    or self.match("IDENT", "ORDINALITY")
                ):
                    raise SQLSyntaxError("expected ORDINALITY after WITH")
                ordinality = True
            alias, columns, definitions = self.parse_table_function_alias(
                name.split(".")[-1]
            )
            return TableFunctionRef(
                name,
                tuple(args),
                alias,
                columns,
                ordinality,
                lateral or self.dialect.name == "postgres",
                definitions,
            )
        if lateral:
            raise SQLSyntaxError(
                "LATERAL must be followed by a parenthesized subquery or table function"
            )
        name = self.parse_identifier()
        alias = self.parse_relation_alias()
        return TableRef(name, alias or name.split(".")[-1])

    def parse_subscript(self, value):
        lower = None
        if self.peek().value != ":":
            lower = self.parse_expression()
        is_slice = self.match("PUNCT", ":") is not None
        upper = None
        if is_slice and self.peek().value != "]":
            upper = self.parse_expression()
        self.expect("PUNCT", "]")
        return ArraySubscript(value, lower, upper, is_slice)

    def parse_rows_from(self, lateral: bool) -> RowsFromRef:
        if not self.dialect.rows_from:
            raise SQLSyntaxError("ROWS FROM is not supported by this dialect")
        self.expect_keyword("ROWS")
        self.expect_word("FROM")
        self.expect("PUNCT", "(")
        entries = []
        while True:
            name = self.parse_identifier()
            self.expect("PUNCT", "(")
            args = []
            if not self.match("PUNCT", ")"):
                while True:
                    args.append(self.parse_expression())
                    if not self.match("PUNCT", ","):
                        break
                self.expect("PUNCT", ")")
            default = name.lower().split(".")[-1]
            alias, columns = default, ()
            definitions: tuple[FunctionColumn, ...] = ()
            if self.match_keyword("AS"):
                self.expect("PUNCT", "(")
                columns, definitions = self.parse_alias_column_list()
            entries.append(
                TableFunctionRef(
                    name, tuple(args), alias, columns, False, True, definitions
                )
            )
            if not self.match("PUNCT", ","):
                break
        self.expect("PUNCT", ")")
        ordinality = False
        if self.match_keyword("WITH"):
            if not (
                self.match("KEYWORD", "ORDINALITY")
                or self.match("IDENT", "ORDINALITY")
            ):
                raise SQLSyntaxError("expected ORDINALITY after WITH")
            ordinality = True
        alias = self.parse_relation_alias()
        columns: tuple[str, ...] = ()
        if alias is not None and self.match("PUNCT", "("):
            names = []
            while True:
                names.append(self.parse_identifier())
                if not self.match("PUNCT", ","):
                    break
            self.expect("PUNCT", ")")
            columns = tuple(names)
            return RowsFromRef(tuple(entries), alias, columns, ordinality)
        return RowsFromRef(tuple(entries), alias, columns, ordinality)

    def parse_table_function_alias(
        self, default: str
    ) -> tuple[str, tuple[str, ...], tuple[FunctionColumn, ...]]:
        alias = None
        if self.match_keyword("AS"):
            alias = self.parse_identifier()
        else:
            token = self.peek()
            if (
                token.kind == "IDENT"
                and token.value.upper() not in CLAUSE_KEYWORDS
            ):
                alias = self.parse_identifier()
        columns: tuple[str, ...] = ()
        definitions: tuple[FunctionColumn, ...] = ()
        if alias is not None and self.match("PUNCT", "("):
            columns, definitions = self.parse_alias_column_list()
        return alias or default, columns, definitions

    def parse_alias_column_list(
        self,
    ) -> tuple[tuple[str, ...], tuple[FunctionColumn, ...]]:
        """`(a, b)` names columns; `(a int, b text)` types them.

        The opening parenthesis is already consumed.
        """
        names = [self.parse_identifier()]
        if self.peek().value in (",", ")"):
            while self.match("PUNCT", ","):
                names.append(self.parse_identifier())
            self.expect("PUNCT", ")")
            return tuple(names), ()
        items = [self.parse_function_column(names[0])]
        while self.match("PUNCT", ","):
            items.append(self.parse_function_column())
        self.expect("PUNCT", ")")
        return (), tuple(items)

    def parse_function_column(self, name: str | None = None) -> FunctionColumn:
        """One `name type` pair of a column definition list."""
        name = name or self.parse_identifier()
        data_type = self.parse_type_name()
        while self.match("PUNCT", "["):
            self.expect("PUNCT", "]")
            data_type += "[]"
        return FunctionColumn(name, data_type)

    def match_word(self, value: str) -> bool:
        return (
            self.match("KEYWORD", value) is not None
            or self.match("IDENT", value) is not None
        )

    def expect_word(self, value: str) -> None:
        if not self.match_word(value):
            found = self.peek()
            raise SQLSyntaxError(
                f"expected {value}, found {found.value or found.kind}"
            )

    def parse_json_table(self, lateral: bool) -> JsonTableRef:
        self.expect("PUNCT", "(")
        source = self.parse_expression()
        self.expect("PUNCT", ",")
        path = self.parse_json_table_path()
        self.expect_word("COLUMNS")
        self.expect("PUNCT", "(")
        columns = self.parse_json_table_columns()
        self.expect("PUNCT", ")")
        self.expect("PUNCT", ")")
        alias = self.parse_relation_alias() or "json_table"
        return JsonTableRef(source, path, columns, alias, lateral)

    def parse_json_table_columns(self) -> tuple:
        columns = []
        seen: set[str] = set()
        if self.match("PUNCT", ")"):
            return ()
        while True:
            if self.match_word("NESTED"):
                self.match_word("PATH")
                path = self.parse_json_table_path()
                self.expect_word("COLUMNS")
                self.expect("PUNCT", "(")
                children = self.parse_json_table_columns()
                self.expect("PUNCT", ")")
                for child_name in self._json_table_column_names(children):
                    lowered = child_name.lower()
                    if lowered in seen:
                        raise SQLSyntaxError(
                            f"duplicate column name {child_name!r}"
                        )
                    seen.add(lowered)
                columns.append(JsonTableNested(path, children))
            else:
                column_name = self.parse_identifier()
                lowered = column_name.lower()
                if lowered in seen:
                    raise SQLSyntaxError(f"duplicate column name {column_name!r}")
                seen.add(lowered)
                if self.match_word("FOR"):
                    self.expect_word("ORDINALITY")
                    columns.append(
                        JsonTableColumn(column_name, kind="ordinality")
                    )
                else:
                    data_type, declared = self.parse_json_table_type()
                    if self.match_word("EXISTS"):
                        self.expect_word("PATH")
                        path = self.parse_json_table_path()
                        kind = "exists"
                    else:
                        self.expect_word("PATH")
                        path = self.parse_json_table_path()
                        kind = "value"
                    on_empty, on_error, default_empty, default_error = (
                        self.parse_json_table_on()
                    )
                    columns.append(
                        JsonTableColumn(
                            column_name,
                            data_type,
                            declared,
                            path,
                            kind,
                            on_empty,
                            on_error,
                            default_empty=default_empty,
                            default_error=default_error,
                        )
                    )
            if not self.match("PUNCT", ","):
                break
        return tuple(columns)

    def _json_table_column_names(self, columns: tuple) -> list[str]:
        names = []
        for column in columns:
            if isinstance(column, JsonTableNested):
                names.extend(self._json_table_column_names(column.columns))
            else:
                names.append(column.name)
        return names

    def parse_json_table_type(self) -> tuple[str, str]:
        token = self.peek()
        if token.kind not in ("IDENT", "KEYWORD"):
            raise SQLSyntaxError(
                f"expected a column type, found {token.value or token.kind}"
            )
        self.advance()
        base = token.value.lower()
        declared = base
        if self.match("PUNCT", "("):
            parts = []
            depth = 1
            while depth:
                current = self.advance()
                if current.kind == "EOF":
                    raise SQLSyntaxError("unterminated type precision")
                if current.kind == "PUNCT" and current.value == "(":
                    depth += 1
                elif current.kind == "PUNCT" and current.value == ")":
                    depth -= 1
                    if not depth:
                        break
                parts.append(current.value)
            declared += "(" + "".join(parts) + ")"
        if self.match_word("UNSIGNED"):
            declared += " unsigned"
        if base == "double" and self.match_word("PRECISION"):
            base = "double"
            declared += " precision"
        return base, declared

    def parse_json_table_path(self) -> str:
        expression = self.parse_expression()
        if not isinstance(expression, Literal) or not isinstance(
            expression.value, str
        ):
            raise SQLSyntaxError("JSON_TABLE path must be a string literal")
        return expression.value

    def parse_json_table_on(self) -> tuple[str, str, object, object]:
        on_empty = "null"
        on_error = "null"
        default_empty = None
        default_error = None
        seen = set()
        while True:
            value = None
            if self.match_word("NULL"):
                mode = "null"
            elif self.match_word("ERROR"):
                mode = "error"
            elif self.match_word("DEFAULT"):
                mode = "default"
                value = self.parse_expression()
            else:
                break
            self.expect_word("ON")
            if self.match_word("EMPTY"):
                key = "empty"
            elif self.match_word("ERROR"):
                key = "error"
            else:
                raise SQLSyntaxError("expected EMPTY or ERROR after ON")
            if key in seen:
                raise SQLSyntaxError(f"duplicate ON {key.upper()} clause")
            seen.add(key)
            if key == "empty":
                on_empty = mode
                if mode == "default":
                    default_empty = value
            else:
                on_error = mode
                if mode == "default":
                    default_error = value
        return on_empty, on_error, default_empty, default_error

    def _parse_alias_columns(self) -> tuple[str, ...]:
        """The `(a, b)` column list a derived table may carry."""
        if not self.match("PUNCT", "("):
            return ()
        names = []
        while True:
            names.append(self.parse_identifier())
            if not self.match("PUNCT", ","):
                break
        self.expect("PUNCT", ")")
        return tuple(names)

    def parse_relation_alias(self, required: bool = False) -> str | None:
        if self.match_keyword("AS"):
            return self.parse_identifier()
        token = self.peek()
        if token.kind == "IDENT" and token.value.upper() not in CLAUSE_KEYWORDS:
            return self.parse_identifier()
        if required:
            raise SQLSyntaxError("subquery in FROM must have an alias")
        return None

    def parse_select_items(self) -> list[SelectItem]:
        items = []
        while True:
            if self.match("PUNCT", "*"):
                expression = Star()
            elif self._qualified_star_ahead():
                qualifier = self.advance().value.lower()
                self.expect("PUNCT", ".")
                self.expect("PUNCT", "*")
                expression = Star(qualifier)
            else:
                expression = self.parse_expression()
                if isinstance(expression, FieldStar):
                    if self.match_keyword("AS"):
                        raise SQLSyntaxError(
                            "AS cannot name a row expansion; list the fields instead"
                        )
                    items.extend(self._field_star_items(expression))
                    if not self.match("PUNCT", ","):
                        break
                    continue
            alias = None
            if self.match_keyword("AS"):
                alias = self.parse_identifier()
            elif self.peek().kind == "IDENT" and self.peek().value.upper() not in CLAUSE_KEYWORDS:
                alias = self.parse_identifier()
            items.append(SelectItem(expression, alias))
            if not self.match("PUNCT", ","):
                break
        return items

    def _field_star_items(self, star: FieldStar) -> list[SelectItem]:
        row = star.row
        if isinstance(row, RowExpr):
            if not row.values:
                raise SQLSyntaxError("(ROW()).* has no fields")
            return [
                SelectItem(FieldAccess(row, f"f{index}"), None)
                for index in range(1, len(row.values) + 1)
            ]
        return [SelectItem(Star(row.name.lower(), composite=True), None)]

    def _qualified_star_ahead(self) -> bool:
        return (
            self.peek().kind in ("IDENT", "KEYWORD")
            and self.peek(1).kind == "PUNCT"
            and self.peek(1).value == "."
            and self.peek(2).kind == "PUNCT"
            and self.peek(2).value == "*"
        )

    def parse_identifier(self) -> str:
        token = self.peek()
        if token.kind not in ("IDENT", "KEYWORD"):
            raise SQLSyntaxError(f"expected an identifier, found {token.value or token.kind}")
        self.advance()
        value = token.value if token.quoted else token.value.lower()
        while self.match("PUNCT", "."):
            nxt = self.peek()
            if nxt.kind not in ("IDENT", "KEYWORD"):
                raise SQLSyntaxError(
                    f"expected an identifier, found {nxt.value or nxt.kind}"
                )
            self.advance()
            value += "." + (nxt.value if nxt.quoted else nxt.value.lower())
        return value

    def parse_cast_type(self) -> str:
        name = self._parse_cast_type_name()
        while self.match("PUNCT", "["):
            self.expect("PUNCT", "]")
            name = name + "[]"
        return name

    def _parse_cast_type_name(self) -> str:
        name = self.parse_identifier()
        lowered = name.lower()
        if lowered in ("double", "character") and self.peek().kind in (
            "IDENT",
            "KEYWORD",
        ):
            extra = self.peek().value.lower()
            if (lowered, extra) in (
                ("double", "precision"),
                ("character", "varying"),
            ):
                self.advance()
                name = f"{lowered} {extra}"
        if self.match("PUNCT", "("):
            depth = 1
            while depth:
                token = self.peek()
                if token.kind == "EOF":
                    raise SQLSyntaxError("unterminated cast type")
                if token.kind == "PUNCT" and token.value == "(":
                    depth += 1
                elif token.kind == "PUNCT" and token.value == ")":
                    depth -= 1
                self.advance()
        return name

    def parse_expression(self, min_precedence: int = 0):
        self._depth += 1
        if self._depth > MAX_EXPRESSION_DEPTH:
            self._depth -= 1
            raise SQLSyntaxError("expression nesting is too deep")
        try:
            return self._parse_expression(min_precedence)
        finally:
            self._depth -= 1

    def _parse_expression(self, min_precedence: int = 0):
        if min_precedence == 0:
            literal = self._bare_literal()
            if literal is not None:
                return literal
        if self.match_keyword("NOT"):
            left = Unary("NOT", self.parse_expression(3))
        else:
            left = self.parse_unary()
        while (
            self.peek().kind == "KEYWORD"
            and self.peek().value == "COLLATE"
            and self.peek(1).kind in ("IDENT", "KEYWORD")
        ):
            self.advance()
            left = Collate(left, self.parse_identifier())
        precedence = {
            "OR": 1,
            "AND": 2,
            "=": 4,
            "!=": 4,
            "<>": 4,
            "<": 4,
            "<=": 4,
            ">": 4,
            ">=": 4,
            "LIKE": 4,
            "ILIKE": 4,
            "GLOB": 4,
            "IN": 4,
            "BETWEEN": 4,
            "<->": 4,
            "<=>": 4,
            "->": 7,
            "->>": 7,
            "#>": 7,
            "#>>": 7,
            "@>": 4,
            "<@": 4,
            "?": 4,
            "?|": 4,
            "?&": 4,
            "||": 1 if self.dialect.name == "mysql" else 5,
            "+": 5,
            "-": 5,
            "*": 6,
            "/": 6,
            "%": 6,
        }
        while True:
            token = self.peek()
            if token.kind == "KEYWORD" and token.value == "IS":
                # IS binds looser than every comparison and arithmetic
                # operator, so `a + 1 IS NULL` means `(a + 1) IS NULL` and
                # `j ->> 'k' IS NULL` means `(j ->> 'k') IS NULL`.
                level = 3
                if level < min_precedence:
                    break
                self.advance()
                negate = self.match_keyword("NOT")
                if self.match_keyword("DISTINCT"):
                    if self.dialect.name == "mysql":
                        raise SQLSyntaxError(
                            "IS DISTINCT FROM is not supported by the mysql dialect"
                        )
                    self.expect_keyword("FROM")
                    right = self.parse_expression(5)
                    left = Binary(
                        "IS NOT DISTINCT FROM" if negate else "IS DISTINCT FROM",
                        left,
                        right,
                    )
                    continue
                self.expect_keyword("NULL")
                left = Unary("IS NOT NULL" if negate else "IS NULL", left)
                continue
            negated = False
            if token.kind == "KEYWORD" and token.value == "NOT":
                following = self.peek(1)
                if not (
                    following.kind == "KEYWORD"
                    and following.value
                    in ("IN", "LIKE", "ILIKE", "GLOB", "BETWEEN")
                ):
                    break
                op = following.value
                level = precedence[op]
                if level < min_precedence:
                    break
                self.advance()
                self.advance()
                negated = True
            else:
                if token.kind == "KEYWORD" and token.value in precedence:
                    op = token.value
                elif token.kind == "OP" and token.value in precedence:
                    op = token.value
                elif token.kind == "PUNCT" and token.value in precedence:
                    op = token.value
                else:
                    break
                level = precedence[op]
                if level < min_precedence:
                    break
                self.advance()
            if op == "ILIKE" and not self.adapter.supports_ilike():
                raise SQLSyntaxError(
                    f"ILIKE is not supported by the {self.dialect.name} dialect"
                )
            if op == "GLOB" and not self.adapter.supports_glob():
                raise SQLSyntaxError(
                    f"GLOB is not supported by the {self.dialect.name} dialect"
                )
            if op == "<=>" and self.dialect.name != "mysql":
                raise SQLSyntaxError(
                    f"<=> is not supported by the {self.dialect.name} dialect"
                )
            if op in ("->", "->>") and not self.adapter.supports_json_arrow():
                raise SQLSyntaxError(
                    f"JSON operators are not supported by the {self.dialect.name} dialect"
                )
            if op in ("#>", "#>>", "@>", "<@", "?", "?|", "?&") and self.dialect.name != "postgres":
                raise SQLSyntaxError(
                    f"JSON operator {op} is not supported by the {self.dialect.name} dialect"
                )
            if op == "IN":
                self.expect("PUNCT", "(")
                if self.peek().kind == "KEYWORD" and self.peek().value in (
                    "SELECT",
                    "WITH",
                    "VALUES",
                ):
                    select = self._parse_statement()
                    if not isinstance(select, SelectStatement):
                        raise SQLSyntaxError("IN subquery must be a SELECT")
                    self.expect("PUNCT", ")")
                    node = Binary("IN", left, SubqueryExpr(select))
                    left = Unary("NOT", node) if negated else node
                    continue
                values = []
                if not self.match("PUNCT", ")"):
                    while True:
                        values.append(self.parse_expression())
                        if not self.match("PUNCT", ","):
                            break
                    self.expect("PUNCT", ")")
                node = Binary("IN", left, ListExpr(tuple(values)))
                left = Unary("NOT", node) if negated else node
                continue
            if op == "BETWEEN":
                low = self.parse_expression(level + 1)
                self.expect_keyword("AND")
                high = self.parse_expression(level + 1)
                node = Binary("BETWEEN", left, TupleExpr((low, high)))
                left = Unary("NOT", node) if negated else node
                continue
            if (
                self.dialect.any_all
                and op in ("=", "!=", "<>", "<", "<=", ">", ">=")
                and self.peek().kind in ("IDENT", "KEYWORD")
                and self.peek().value.upper() in ("ANY", "ALL", "SOME")
                and self.peek(1).value == "("
            ):
                kind = self.peek().value.upper()
                self.advance()
                self.advance()
                if self.peek().kind == "KEYWORD" and self.peek().value in ("SELECT", "WITH"):
                    select = self._parse_statement()
                    if not isinstance(select, SelectStatement):
                        raise SQLSyntaxError("ANY/ALL subquery must be a SELECT")
                    # ``x op ANY (SELECT ...)`` is the quantified form of
                    # ``IN (SELECT ...)``: the same single column, folded with
                    # three-valued logic.
                    self.expect("PUNCT", ")")
                    node = Binary(
                        op,
                        left,
                        AnyAll("ANY" if kind == "SOME" else kind, SubqueryExpr(select)),
                    )
                    left = Unary("NOT", node) if negated else node
                    continue
                inner = self.parse_expression()
                self.expect("PUNCT", ")")
                node = Binary(op, left, AnyAll("ANY" if kind == "SOME" else kind, inner))
                left = Unary("NOT", node) if negated else node
                continue
            right = self.parse_expression(level + 1)
            escape = None
            if (
                op in ("LIKE", "ILIKE")
                and self.peek().kind in ("IDENT", "KEYWORD")
                and self.peek().value.upper() == "ESCAPE"
            ):
                self.advance()
                escape = self.parse_primary()
            node = Binary(op, left, right, escape)
            left = Unary("NOT", node) if negated else node
        return left

    def parse_unary(self):
        if self.match_keyword("EXISTS"):
            self.expect("PUNCT", "(")
            select = self._parse_statement()
            if not isinstance(select, SelectStatement):
                raise SQLSyntaxError("EXISTS requires a SELECT")
            self.expect("PUNCT", ")")
            return Exists(select)
        if self.match("PUNCT", "-"):
            return Unary("-", self.parse_unary())
        if self.match("PUNCT", "+"):
            return self.parse_unary()
        value = self.parse_primary()
        while True:
            if self.match("PUNCT", "["):
                value = self.parse_subscript(value)
                continue
            if self.dialect.name == "postgres" and self.match("PUNCT", "::"):
                value = Cast(value, self.parse_cast_type())
                continue
            if (
                self.dialect.name == "postgres"
                and isinstance(value, (RowExpr, ColumnRef))
                and self.match("PUNCT", ".")
            ):
                if self.match("PUNCT", "*"):
                    value = FieldStar(value)
                else:
                    value = FieldAccess(value, self.parse_identifier())
                continue
            break
        return value

    def parse_window_clause(self) -> tuple[tuple[str, WindowSpec], ...]:
        if not self.match_keyword("WINDOW"):
            return ()
        windows: list[tuple[str, WindowSpec]] = []
        seen: set[str] = set()
        named: dict[str, WindowSpec] = {}
        while True:
            name = self.parse_identifier()
            if name.lower() in seen:
                raise SQLError(
                    f'window "{name}" is already defined', code="42710"
                )
            seen.add(name.lower())
            self.expect_keyword("AS")
            if not self.peek().kind == "PUNCT":
                raise SQLSyntaxError("WINDOW name AS needs a parenthesised spec")
            spec = self.parse_window_spec()
            if spec.name is not None:
                base = named.get(spec.name.lower())
                if base is None:
                    raise SQLError(
                        f'window "{spec.name}" does not exist', code="42P20"
                    )
                spec = _merge_window_spec(base, spec)
            named[name.lower()] = spec
            windows.append((name, spec))
            if not self.match("PUNCT", ","):
                break
        return tuple(windows)

    def resolve_window_names(self, statement: SelectStatement) -> SelectStatement:
        """Replace `OVER w` references with the named spec from the clause."""
        windows = {name.lower(): spec for name, spec in statement.windows}
        if not windows and not _contains_window(statement):
            return statement

        def resolve(node):
            if isinstance(node, Window) and node.spec.name is not None:
                base = windows.get(node.spec.name.lower())
                if base is None:
                    raise SQLError(
                        f'window "{node.spec.name}" does not exist', code="42P20"
                    )
                return Window(node.function, _merge_window_spec(base, node.spec))
            return node

        items = tuple(
            replace(item, expression=map_expression(item.expression, resolve))
            for item in statement.items
        )
        order = tuple(
            replace(item, expression=map_expression(item.expression, resolve))
            for item in statement.order
        )
        having = (
            None
            if statement.having is None
            else map_expression(statement.having, resolve)
        )
        set_ops = tuple(
            replace(
                operation,
                statement=self.resolve_window_names(operation.statement),
            )
            if isinstance(operation.statement, SelectStatement)
            else operation
            for operation in statement.set_ops
        )
        return replace(
            statement, items=items, order=order, having=having, set_ops=set_ops
        )

    def parse_window_spec(self) -> WindowSpec:
        if not self.match("PUNCT", "("):
            if self.peek().kind not in ("IDENT", "KEYWORD"):
                raise SQLSyntaxError("expected a window name or (")
            return WindowSpec(name=self.parse_identifier())
        name = None
        if self.peek().kind == "IDENT":
            name = self.parse_identifier()
        partition_by = []
        if self.match_keyword("PARTITION"):
            self.expect_keyword("BY")
            while True:
                partition_by.append(self.parse_expression())
                if not self.match("PUNCT", ","):
                    break
        order = self.parse_order_items()
        frame = None
        if self.match_keyword("ROWS") or self.match_keyword("RANGE"):
            words = [self.previous().value.upper()]
            depth = 0
            while True:
                token = self.peek()
                if token.kind == "PUNCT" and token.value == ")" and depth == 0:
                    break
                if token.kind == "EOF":
                    raise SQLSyntaxError("unterminated window frame")
                if token.kind == "PUNCT" and token.value == "(":
                    depth += 1
                elif token.kind == "PUNCT" and token.value == ")":
                    depth -= 1
                words.append(self.advance().value.upper())
            frame = " ".join(words)
        self.expect("PUNCT", ")")
        return WindowSpec(tuple(partition_by), order, frame, name)

    def parse_case(self) -> CaseExpr:
        self.expect_keyword("CASE")
        operand = None
        if not (self.peek().kind == "KEYWORD" and self.peek().value == "WHEN"):
            operand = self.parse_expression()
        branches = []
        while self.match_keyword("WHEN"):
            condition = self.parse_expression()
            self.expect_keyword("THEN")
            result = self.parse_expression()
            branches.append((condition, result))
        if not branches:
            raise SQLSyntaxError("CASE needs at least one WHEN branch")
        otherwise = None
        if self.match_keyword("ELSE"):
            otherwise = self.parse_expression()
        self.expect_keyword("END")
        return CaseExpr(operand, tuple(branches), otherwise)

    def _bare_literal(self):
        """Read a literal that ends an argument list without the full ladder.

        A 1,000-row ``VALUES`` clause holds 5,000 bare literals. When the token
        after a literal is ``,`` or ``)`` no operator can follow it, so the
        precedence chain cannot add anything. Scalar literals are built here
        directly instead of walking ``parse_primary``.
        """
        token = self.peek()
        if token.kind not in ("NUMBER", "STRING") and not (
            token.kind == "KEYWORD" and token.value in ("TRUE", "FALSE", "NULL")
        ):
            return None
        following = self.peek(1)
        if following.kind != "PUNCT" or following.value not in (",", ")"):
            return None
        token = self.advance()
        if token.kind == "NUMBER":
            try:
                if any(c in token.value for c in ".eE"):
                    value = float(token.value)
                    if not math.isfinite(value):
                        raise SQLSyntaxError("numeric literal is out of range")
                    return Literal(value)
                return Literal(int(token.value))
            except (ValueError, OverflowError):
                raise SQLSyntaxError("numeric literal is out of range") from None
        if token.kind == "STRING":
            return Literal(token.value)
        return Literal({"TRUE": True, "FALSE": False, "NULL": None}[token.value])

    def parse_interval_call(self, name: str):
        """MySQL date arithmetic: `DATE_ADD(d, INTERVAL 1 MONTH)` or `ADDDATE(d, 7)`."""
        args = [self.parse_expression()]
        while self.match("PUNCT", ","):
            token = self.peek()
            if token.kind in ("IDENT", "KEYWORD") and token.value.upper() == "INTERVAL":
                self.advance()
                amount = self.parse_expression()
                unit = self.parse_identifier()
                args.extend([amount, Literal(unit.lower())])
                continue
            args.append(self.parse_expression())
        self.expect("PUNCT", ")")
        return Function(name, tuple(args))

    def parse_primary(self):
        token = self.peek()
        if (
            token.kind in ("IDENT", "KEYWORD")
            and token.value.upper() == "ROW"
            and self.peek(1).value == "("
        ):
            if self.dialect.name != "postgres":
                raise SQLSyntaxError(
                    f"ROW constructors are not supported by the {self.dialect.name} dialect"
                )
            self.advance()
            self.expect("PUNCT", "(")
            values = []
            if not self.match("PUNCT", ")"):
                while True:
                    values.append(self.parse_expression())
                    if not self.match("PUNCT", ","):
                        break
                self.expect("PUNCT", ")")
            return RowExpr(tuple(values))
        if token.kind == "KEYWORD" and token.value == "CASE":
            return self.parse_case()
        if self.match("PUNCT", "*"):
            return Star()
        if token.kind == "NUMBER":
            self.advance()
            try:
                if any(c in token.value for c in ".eE"):
                    value = float(token.value)
                    if not math.isfinite(value):
                        raise SQLSyntaxError("numeric literal is out of range")
                    return Literal(value)
                return Literal(int(token.value))
            except (ValueError, OverflowError):
                raise SQLSyntaxError("numeric literal is out of range") from None
        if token.kind == "STRING":
            self.advance()
            return Literal(token.value)
        if token.kind == "PARAM":
            self.advance()
            return Param(int(token.value))
        if self.match("PUNCT", "@"):
            if not self.match("PUNCT", "@"):
                raise SQLSyntaxError("user variables are not supported")
            return VariableRef(self.parse_variable_name())
        if token.kind == "NAMED_PARAM":
            self.advance()
            return Param(token.value)
        if (
            token.kind in ("IDENT", "KEYWORD")
            and token.value.upper() in ("DATE", "TIMESTAMP")
            and self.peek(1).kind == "STRING"
            and self.dialect.name == "postgres"
        ):
            self.advance()
            amount = self.parse_primary()
            return Cast(amount, token.value.upper().lower())
        if token.kind in ("IDENT", "KEYWORD") and token.value.upper() == "POSITION":
            self.advance()
            self.expect("PUNCT", "(")
            needle = self.parse_primary()
            self.expect_keyword("IN")
            haystack = self.parse_expression()
            self.expect("PUNCT", ")")
            return Function("strpos", (haystack, needle))
        if token.kind in ("IDENT", "KEYWORD") and token.value.upper() == "ARRAY":
            self.advance()
            if not self.match("PUNCT", "["):
                raise SQLSyntaxError("ARRAY must be followed by [ ... ]")
            items = []
            if not self.match("PUNCT", "]"):
                while True:
                    items.append(self.parse_expression())
                    if self.match("PUNCT", "]"):
                        break
                    self.expect("PUNCT", ",")
            return Function("array", tuple(items))
        if token.kind in ("IDENT", "KEYWORD") and token.value.upper() == "INTERVAL":
            if self.dialect.name == "postgres":
                self.advance()
                if self.peek().kind != "STRING":
                    raise SQLSyntaxError("INTERVAL requires a string literal")
                amount = self.parse_primary()
                qualifier = ""
                if (
                    self.peek().kind in ("IDENT", "KEYWORD")
                    and self.peek().value.lower() in INTERVAL_UNITS
                ):
                    qualifier = self.parse_identifier().lower()
                return Function("interval", (amount, Literal(qualifier)))
            raise SQLSyntaxError(
                "INTERVAL is only supported inside DATE_ADD/DATE_SUB"
            )
        if token.kind == "KEYWORD" and token.value in ("TRUE", "FALSE", "NULL"):
            self.advance()
            return Literal({"TRUE": True, "FALSE": False, "NULL": None}[token.value])
        if token.kind == "KEYWORD" and token.value == "DEFAULT":
            self.advance()
            return DefaultValue()
        if token.kind == "KEYWORD" and token.value == "EXTRACT":
            self.advance()
            self.expect("PUNCT", "(")
            field = self.parse_identifier()
            self.expect_keyword("FROM")
            value = self.parse_expression()
            self.expect("PUNCT", ")")
            return Function("extract", (Literal(field.lower()), value))
        if token.kind in ("IDENT", "KEYWORD") and token.value.upper() == "CAST":
            self.advance()
            self.expect("PUNCT", "(")
            value = self.parse_expression()
            self.expect_keyword("AS")
            data_type = self.parse_cast_type()
            self.expect("PUNCT", ")")
            return Cast(value, data_type)
        if token.kind in ("IDENT", "KEYWORD"):
            name = self.parse_identifier()
            if self.match("PUNCT", "("):
                if name.lower() in ("date_add", "date_sub", "adddate", "subdate"):
                    return self.parse_interval_call(name.lower())
                if name.lower() == "timestampdiff":
                    # The unit is a bare keyword in MySQL, not a column.
                    unit = self.parse_identifier()
                    args = [Literal(unit.lower())]
                    while self.match("PUNCT", ","):
                        args.append(self.parse_expression())
                    self.expect("PUNCT", ")")
                    return Function("timestampdiff", tuple(args))
                distinct = self.match_keyword("DISTINCT")
                args = []
                order_by = ()
                separator = None
                if not self.match("PUNCT", ")"):
                    while True:
                        args.append(self.parse_expression())
                        if not self.match("PUNCT", ","):
                            break
                    if name.lower() in (
                        "group_concat",
                        "string_agg",
                        "array_agg",
                        "json_agg",
                        "jsonb_agg",
                        "json_group_array",
                        "json_group_object",
                    ):
                        order_by = self.parse_order_items()
                    if (
                        name.lower() == "group_concat"
                        and self.peek().kind == "IDENT"
                        and self.peek().value.upper() == "SEPARATOR"
                    ):
                        self.advance()
                        if self.dialect.name != "mysql":
                            raise SQLSyntaxError(
                                "SEPARATOR is only supported by the mysql dialect"
                            )
                        separator = self.parse_expression()
                    self.expect("PUNCT", ")")
                within_group = ()
                if self.match_word("WITHIN"):
                    if not self.dialect.within_group:
                        raise SQLSyntaxError(
                            "WITHIN GROUP is not supported by the "
                            f"{self.dialect.name} dialect"
                        )
                    self.expect_word("GROUP")
                    self.expect("PUNCT", "(")
                    within_group = self.parse_order_items()
                    if not within_group:
                        raise SQLSyntaxError(
                            "WITHIN GROUP needs an ORDER BY clause"
                        )
                    self.expect("PUNCT", ")")
                filter_expression = None
                if self.match_keyword("FILTER"):
                    if not self.adapter.supports_aggregate_filter():
                        raise SQLSyntaxError(
                            f"FILTER is not supported by the {self.dialect.name} dialect"
                        )
                    self.expect("PUNCT", "(")
                    self.expect_keyword("WHERE")
                    filter_expression = self.parse_expression()
                    self.expect("PUNCT", ")")
                function = Function(
                    name,
                    tuple(args),
                    distinct,
                    filter_expression,
                    separator,
                    order_by,
                    within_group,
                )
                if self.match_keyword("OVER"):
                    if not self.adapter.supports_window():
                        raise SQLSyntaxError(
                            f"window functions are not supported by the {self.dialect.name} dialect"
                        )
                    return Window(function, self.parse_window_spec())
                return function
            return ColumnRef(name)
        if self.match("PUNCT", "("):
            if self.peek().kind == "KEYWORD" and self.peek().value in (
                "SELECT",
                "WITH",
                "VALUES",
            ):
                select = self._parse_statement()
                if not isinstance(select, SelectStatement):
                    raise SQLSyntaxError("subquery must be a SELECT")
                self.expect("PUNCT", ")")
                return SubqueryExpr(select)
            first = self.parse_expression()
            if self.match("PUNCT", ","):
                if self.dialect.name != "postgres":
                    raise SQLSyntaxError(
                        f"row values are not supported by the {self.dialect.name} dialect"
                    )
                values = [first]
                while True:
                    values.append(self.parse_expression())
                    if not self.match("PUNCT", ","):
                        break
                self.expect("PUNCT", ")")
                return RowExpr(tuple(values))
            self.expect("PUNCT", ")")
            return first
        raise SQLSyntaxError(f"unexpected token {token.value or token.kind}")


def parse(sql: str, dialect: str | Dialect | SqlAdapter | None = None):
    if len(sql) > MAX_SQL_BYTES:
        raise SQLSyntaxError("SQL statement is too large")
    adapter = resolve_sql_adapter(dialect)
    try:
        return Parser(tokenize(sql, adapter), adapter, source=sql).parse()
    except RecursionError:
        raise SQLSyntaxError("statement nesting is too deep") from None


def split_statements(
    sql: str, dialect: str | Dialect | SqlAdapter | None = None
) -> list[str]:
    resolved = resolve_sql_adapter(dialect).dialect
    statements: list[str] = []
    start = 0
    index = 0
    quote: str | None = None
    while index < len(sql):
        char = sql[index]
        if quote:
            if quote == "'" and resolved.backslash_escapes and char == "\\":
                index += 2
                continue
            if char == quote:
                if index + 1 < len(sql) and sql[index + 1] == quote:
                    index += 2
                    continue
                quote = None
            index += 1
            continue
        if sql.startswith("/*", index):
            close = sql.find("*/", index + 2)
            index = len(sql) if close < 0 else close + 2
            continue
        if sql.startswith("--", index) or (
            char == "#" and resolved.hash_comments
        ):
            newline = sql.find("\n", index)
            index = len(sql) if newline < 0 else newline + 1
            continue
        if char == "'" or char in resolved.identifier_quotes:
            quote = char
            index += 1
            continue
        if char == ";":
            piece = sql[start:index].strip()
            if piece:
                statements.append(piece)
            start = index + 1
        index += 1
    piece = sql[start:].strip()
    if piece:
        statements.append(piece)
    return statements
