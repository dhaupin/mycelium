"""Deterministic query planner for the shared SQL engine.

The planner uses one of two strategies. A vector `ORDER BY ... <-> ...` with a `LIMIT`
uses the index through ``MyceliumDB.search_with_budget``. Everything else scans
the collection, pushing a supported SQL predicate into the payload index when
possible. Unsupported predicates and non-L2 vector metrics fall back to an
exact scan; the plan records why.
"""

from __future__ import annotations

from dataclasses import dataclass

from .base import resolve_sql_adapter
from .errors import SQLError
from .parser import (
    Binary,
    ColumnRef,
    Function,
    ListExpr,
    Literal,
    Param,
    SelectStatement,
    TupleExpr,
    Unary,
)

COMPARISONS = {
    "=": "$eq",
    "!=": "$ne",
    "<>": "$ne",
    "<": "$lt",
    "<=": "$lte",
    ">": "$gt",
    ">=": "$gte",
}


@dataclass(frozen=True)
class VectorOrder:
    expression: object
    metric: str
    descending: bool


@dataclass(frozen=True)
class SelectPlan:
    strategy: str
    table: str | None
    index: str | None
    source: str | None
    where: dict | None
    where_pushdown: bool
    vector_order: VectorOrder | None
    k: int | None
    limit: int | None
    offset: int
    estimated_candidates: int
    budget: dict | None
    fallback: str | None
    # A superset filter for a predicate that did not translate whole. It is not
    # the plan: `where` is the only field a consumer may treat as the predicate,
    # and a partial filter only ever narrows a scan whose rows are still checked.
    where_partial: dict | None = None

    def to_dict(self) -> dict:
        plan = {
            "version": 1,
            "strategy": self.strategy,
            "table": self.table,
            "index": self.index,
            "source": self.source,
            "where": self.where,
            "where_pushdown": self.where_pushdown,
            "vector_order": (
                {
                    "metric": self.vector_order.metric,
                    "descending": self.vector_order.descending,
                }
                if self.vector_order is not None
                else None
            ),
            "k": self.k,
            "limit": self.limit,
            "offset": self.offset,
            "estimated_candidates": self.estimated_candidates,
            "budget": self.budget,
            "fallback": self.fallback,
        }
        if self.where_partial is not None:
            plan["where_partial"] = self.where_partial
        return plan


def build_select_plan(
    db,
    statement: SelectStatement,
    params,
    table,
    limit: int | None,
    offset: int,
    budget=None,
    dialect=None,
) -> SelectPlan:
    adapter = resolve_sql_adapter(dialect)
    where = None
    where_partial = None
    if statement.where is not None:
        allow_range = adapter.supports_payload_range_pushdown() or range_pushdown_allowed(
            db, table, statement.where, params, adapter
        )
        where = to_json_filter(
            statement.where, table, params, adapter, allow_range=allow_range
        )
        if where is None:
            where_partial, _complete = to_json_filter_parts(
                statement.where, table, params, adapter, allow_range=allow_range
            )
            if where_partial is not None and not _partial_narrows(db, where_partial):
                where_partial = None
    vector_order = (
        find_vector_order(statement, table.vector)
        if table is not None and table.vector is not None
        else None
    )
    fallback = None
    strategy = "scan"
    k = None
    if vector_order is not None:
        if vector_order.descending:
            fallback = "descending_vector_order"
        elif vector_order.metric != "l2":
            fallback = "metric_not_indexed"
        elif limit is None:
            fallback = "no_limit"
        else:
            strategy = "vector_search"
            k = offset + limit
    if statement.where is not None and where is None:
        fallback = fallback or "where_not_pushable"
        strategy = "scan"
    if strategy == "vector_search" and k == 0:
        strategy = "scan"
        fallback = "zero_limit"
    estimated = (
        db._search_candidate_count(where)
        if strategy == "vector_search"
        else _scan_candidates(db, where)
    )
    return SelectPlan(
        strategy=strategy,
        table=statement.table,
        index=db.store.index_name,
        source=db.scanned,
        where=where,
        where_pushdown=where is not None,
        vector_order=vector_order,
        k=k,
        limit=limit,
        offset=offset,
        estimated_candidates=estimated,
        budget=budget.to_dict() if budget is not None else None,
        fallback=fallback,
        where_partial=where_partial,
    )


def find_vector_order(
    statement: SelectStatement,
    vector_column: str,
    alias: str | None = None,
    qualified_only: bool = False,
):
    if vector_column is None or len(statement.order) != 1:
        return None
    item = statement.order[0]
    expression = item.expression
    if (
        isinstance(expression, Literal)
        and isinstance(expression.value, int)
        and not isinstance(expression.value, bool)
        and 1 <= expression.value <= len(statement.items)
    ):
        expression = statement.items[expression.value - 1].expression
    else:
        expression = resolve_alias(statement, expression)
    if isinstance(expression, Binary) and expression.op == "<->":
        if _is_column(expression.left, vector_column, alias, qualified_only):
            return VectorOrder(expression.right, "l2", item.descending)
        if _is_column(expression.right, vector_column, alias, qualified_only):
            return VectorOrder(expression.left, "l2", item.descending)
    if isinstance(expression, Function):
        name = expression.name.lower().split(".")[-1]
        if name == "vector_distance" and len(expression.args) in (2, 3):
            if _is_column(
                expression.args[0], vector_column, alias, qualified_only
            ):
                metric = "l2"
                if len(expression.args) == 3 and isinstance(expression.args[2], Literal):
                    metric = str(expression.args[2].value).lower()
                return VectorOrder(expression.args[1], metric, item.descending)
    return None


def resolve_alias(statement: SelectStatement, expression):
    if not isinstance(expression, ColumnRef):
        return expression
    name = expression.name.split(".")[-1].lower()
    for item in statement.items:
        if item.alias and item.alias.lower() == name:
            return item.expression
    return expression


_RANGE_OPS = ("<", "<=", ">", ">=")


def _ordered_comparisons(expression):
    if isinstance(expression, Binary):
        if expression.op == "AND":
            yield from _ordered_comparisons(expression.left)
            yield from _ordered_comparisons(expression.right)
        elif expression.op in _RANGE_OPS or expression.op == "BETWEEN":
            yield expression


def range_pushdown_allowed(db, table, expression, params, adapter) -> bool:
    """True when every ordered comparison is complete from the payload index.

    The index orders values of one kind, so an ordered range answers exactly
    when the column holds one storage class that matches the bound: numbers for
    a numeric bound, strings for a text bound. SQLite orders storage classes, so
    a mixed column stays on the exact scan.
    """
    store = getattr(db, "store", None)
    if store is None or table is None:
        return False
    comparisons = list(_ordered_comparisons(expression))
    if not comparisons:
        return False
    index = getattr(store, "_payload_index", None)
    if index is None:
        # The kind check below needs the index. Build it here, the way
        # `payload_candidates` does, because a row scan never builds it and the
        # next range query would take the same slow path again.
        kinds_for = getattr(store, "payload_field_kinds", None)
        if kinds_for is None:
            return False
    else:
        kinds_for = index.field_kinds
    for comparison in comparisons:
        field = _payload_field(comparison.left, table)
        if field is None:
            return False
        if comparison.op == "BETWEEN":
            if not isinstance(comparison.right, TupleExpr):
                return False
            bounds = [_literal(value, params) for value in comparison.right.values]
        else:
            bounds = [_literal(comparison.right, params)]
        if any(bound is _UNSUPPORTED or bound is None for bound in bounds):
            return False
        if all(
            isinstance(bound, (int, float)) and not isinstance(bound, bool)
            for bound in bounds
        ):
            expected = "number"
        elif all(isinstance(bound, str) for bound in bounds):
            expected = "string"
        else:
            return False
        if kinds_for(field) != {expected}:
            return False
    return True


# A partial filter must at least halve the scan before its candidate set is
# worth building; below that the plain ordered scan is the cheaper shape.
PARTIAL_SCAN_DIVISOR = 2


def _partial_narrows(db, where_partial) -> bool:
    total = len(db)
    if total <= 1:
        return False
    return _scan_candidates(db, where_partial) * PARTIAL_SCAN_DIVISOR <= total


def _and_conjuncts(expression) -> list:
    if isinstance(expression, Binary) and expression.op == "AND":
        return [*_and_conjuncts(expression.left), *_and_conjuncts(expression.right)]
    return [expression]


def to_json_filter_parts(expression, table, params, dialect=None, *, allow_range=False):
    """Translate the conjuncts of an ``AND`` tree on their own.

    Returns ``(filter, complete)``. ``filter`` is the ``AND`` of the conjuncts
    that translate, so it is a superset of the SQL predicate; ``complete`` is
    true when every conjunct translated, which is when ``filter`` may stand in
    for the whole predicate. A caller that still evaluates the predicate row by
    row may use an incomplete filter to narrow candidates.
    """
    adapter = resolve_sql_adapter(dialect)
    parts = []
    complete = True
    for conjunct in _and_conjuncts(expression):
        translated = to_json_filter(
            conjunct, table, params, adapter, allow_range=allow_range
        )
        if translated is None:
            complete = False
            continue
        parts.append(translated)
    if not parts:
        return None, False
    return (parts[0] if len(parts) == 1 else {"$and": parts}), complete


def to_json_filter(expression, table, params, dialect=None, *, allow_range=False):
    adapter = resolve_sql_adapter(dialect)
    if isinstance(expression, Binary):
        if expression.op in ("AND", "OR"):
            children = [
                to_json_filter(
                    expression.left, table, params, adapter, allow_range=allow_range
                ),
                to_json_filter(
                    expression.right, table, params, adapter, allow_range=allow_range
                ),
            ]
            if any(child is None for child in children):
                return None
            return {"$and" if expression.op == "AND" else "$or": children}
        if expression.op in COMPARISONS:
            if (
                not allow_range
                and not adapter.supports_payload_range_pushdown()
                and expression.op in _RANGE_OPS
            ):
                # SQLite orders storage classes, so a numeric payload index
                # cannot represent "text is greater than any number".
                return None
            field, value = _field_and_value(expression, table, params, adapter)
            if field is None:
                return None
            if value is None:
                # A comparison with NULL is unknown, so no row matches and no
                # filter can stand in for it.
                return None
            if isinstance(value, str) and not adapter.supports_text_pushdown():
                return None
            operator = COMPARISONS[expression.op]
            if operator == "$eq":
                return {field: value}
            if operator == "$ne":
                # SQL excludes NULL from ``<>``, but the JSON filter treats a
                # present null as a value, so both sides are needed.
                return {"$and": [{field: {"$ne": None}}, {field: {"$ne": value}}]}
            return {field: {operator: value}}
        if expression.op == "IN":
            field = _payload_field(expression.left, table)
            if field is None or not isinstance(expression.right, ListExpr):
                return None
            values = [_literal(value, params) for value in expression.right.values]
            if any(value is _UNSUPPORTED for value in values):
                return None
            coerced = [
                _coerce(value, table, field, adapter) for value in values
            ]
            if any(value is _UNSUPPORTED for value in coerced):
                return None
            if not adapter.supports_text_pushdown() and any(
                isinstance(value, str) for value in coerced
            ):
                return None
            # A NULL list entry never matches and leaves every other row
            # unknown, so the null-free list is the exact SQL answer.
            return {field: {"$in": [value for value in coerced if value is not None]}}
        if expression.op == "BETWEEN":
            if not allow_range and not adapter.supports_payload_range_pushdown():
                return None
            field = _payload_field(expression.left, table)
            if field is None or not isinstance(expression.right, TupleExpr):
                return None
            low = _literal(expression.right.values[0], params)
            high = _literal(expression.right.values[1], params)
            if low is _UNSUPPORTED or high is _UNSUPPORTED:
                return None
            low = _coerce(low, table, field, adapter)
            high = _coerce(high, table, field, adapter)
            if low is _UNSUPPORTED or high is _UNSUPPORTED:
                return None
            if not adapter.supports_text_pushdown() and (
                isinstance(low, str) or isinstance(high, str)
            ):
                return None
            return {field: {"$gte": low, "$lte": high}}
    if isinstance(expression, Unary) and expression.op in ("IS NULL", "IS NOT NULL"):
        field = _payload_field(expression.operand, table)
        if field is None:
            return None
        if expression.op == "IS NOT NULL":
            return {field: {"$ne": None}}
        # A payload that never carried the field reads as NULL in SQL, and the
        # filter's equality needs the field present, so match both shapes.
        return {"$or": [{field: None}, {field: {"$exists": False}}]}
    return None


def _field_and_value(expression: Binary, table, params, dialect=None):
    adapter = resolve_sql_adapter(dialect)
    left_field = _payload_field(expression.left, table)
    if left_field is not None:
        value = _literal(expression.right, params)
        if value is _UNSUPPORTED:
            return None, None
        value = _coerce(value, table, left_field, adapter)
        if value is _UNSUPPORTED:
            return None, None
        return left_field, value
    right_field = _payload_field(expression.right, table)
    if right_field is not None:
        value = _literal(expression.left, params)
        if value is _UNSUPPORTED:
            return None, None
        value = _coerce(value, table, right_field, adapter)
        if value is _UNSUPPORTED:
            return None, None
        return right_field, value
    return None, None


def _payload_field(expression, table) -> str | None:
    if not isinstance(expression, ColumnRef):
        return None
    name = expression.name.split(".")[-1]
    lowered = name.lower()
    hidden = {name.lower() for name in table.primary_key()}
    if table.vector is not None:
        hidden.add(table.vector.lower())
    if lowered in hidden:
        return None
    try:
        return table.column(name).name
    except KeyError:
        return None


def _is_column(
    expression, name: str, alias: str | None = None, qualified_only: bool = False
) -> bool:
    if not isinstance(expression, ColumnRef):
        return False
    parts = expression.name.split(".")
    if parts[-1].lower() != name.lower():
        return False
    if qualified_only and len(parts) == 1:
        return False
    if alias is not None and len(parts) > 1 and parts[0].lower() != alias.lower():
        return False
    return True


class _Unsupported:
    pass


_UNSUPPORTED = _Unsupported()


def _literal(expression, params):
    if isinstance(expression, Literal):
        return expression.value
    if isinstance(expression, Param):
        if isinstance(expression.name, int):
            if isinstance(params, dict) or params is None or expression.name - 1 >= len(params):
                return _UNSUPPORTED
            return params[expression.name - 1]
        if not isinstance(params, dict) or expression.name not in params:
            return _UNSUPPORTED
        return params[expression.name]
    return _UNSUPPORTED


def _coerce(value, table, field: str, dialect=None):
    adapter = resolve_sql_adapter(dialect)
    try:
        column = table.column(field)
    except KeyError:
        return value
    if value is None:
        return None
    try:
        return adapter.coerce_value(
            value, column.data_type, column.declared_type
        )
    except SQLError:
        return _UNSUPPORTED


def _scan_candidates(db, where) -> int:
    if where is None:
        return len(db)
    exact_count = getattr(db.store, "payload_exact_count", None)
    if exact_count is not None:
        counted = exact_count(where)
        if counted is not None:
            return counted
    estimate_count = getattr(db.store, "payload_estimate_count", None)
    if estimate_count is not None:
        counted = estimate_count(where)
        if counted is not None:
            return min(counted, len(db))
    candidate_count = getattr(db.store, "payload_candidate_count", None)
    if candidate_count is not None:
        counted = candidate_count(where)
        return len(db) if counted is None else counted
    candidate_keys = db.store.payload_candidates(where)
    return len(db) if candidate_keys is None else len(candidate_keys)
