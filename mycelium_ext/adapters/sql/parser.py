"""A deliberately small SQL parser for the PostgreSQL slice.

The parser accepts SELECT, single-table INSERT/UPDATE/DELETE with RETURNING,
SQLite DDL and PRAGMA, transactions, EXPLAIN, SHOW, SET, and DISCARD. It is not
a PostgreSQL grammar.
Unsupported syntax raises a clear error instead of being silently rewritten.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from .base import SqlAdapter, resolve_sql_adapter
from .dialect import Dialect


class SQLSyntaxError(ValueError):
    pass


@dataclass(frozen=True)
class Token:
    kind: str
    value: str
    quoted: bool = False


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
    "DROP",
    "TABLE",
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
}


_BACKSLASH_ESCAPES = {
    "0": "\0",
    "b": "\b",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "Z": "\x1a",
}


def tokenize(
    sql: str, dialect: str | Dialect | SqlAdapter | None = None
) -> list[Token]:
    adapter = resolve_sql_adapter(dialect)
    dialect = adapter.dialect
    tokens: list[Token] = []
    index = 0
    length = len(sql)
    param_index = 0
    while index < length:
        char = sql[index]
        if char.isspace():
            index += 1
            continue
        if sql.startswith("/*", index):
            close = sql.find("*/", index + 2)
            if close < 0:
                raise SQLSyntaxError("unterminated block comment")
            index = close + 2
            continue
        if sql.startswith("--", index) or (char == "#" and dialect.hash_comments):
            newline = sql.find("\n", index)
            index = length if newline < 0 else newline + 1
            continue
        if char == "'":
            index += 1
            value = []
            while index < length:
                if dialect.backslash_escapes and sql[index] == "\\":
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
        if char in dialect.identifier_quotes:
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
        if char == "?" and dialect.question_params:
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
            if adapter.supports_named_parameter("$") and index < length and (
                sql[index].isalpha() or sql[index] == "_"
            ):
                index += 1
                while index < length and (sql[index].isalnum() or sql[index] == "_"):
                    index += 1
                tokens.append(Token("NAMED_PARAM", sql[start:index]))
                continue
            raise SQLSyntaxError("expected a positional parameter after $")
        if char == "@" and adapter.supports_named_parameter("@"):
            start = index + 1
            index = start
            while index < length and (sql[index].isalnum() or sql[index] == "_"):
                index += 1
            if index == start:
                raise SQLSyntaxError("expected a named parameter after @")
            tokens.append(Token("NAMED_PARAM", sql[start:index]))
            continue
        if char == ":" and adapter.supports_named_parameter(":"):
            start = index + 1
            index = start
            while index < length and (sql[index].isalnum() or sql[index] == "_"):
                index += 1
            if index == start:
                raise SQLSyntaxError("expected a named parameter after :")
            tokens.append(Token("NAMED_PARAM", sql[start:index]))
            continue
        if char.isdigit() or (
            char == "." and index + 1 < length and sql[index + 1].isdigit()
        ):
            start = index
            while index < length and (sql[index].isdigit() or sql[index] == "."):
                index += 1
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
            while index < length and (sql[index].isalnum() or sql[index] in "_$"):
                index += 1
            value = sql[start:index]
            upper = value.upper()
            tokens.append(Token("KEYWORD" if upper in KEYWORDS else "IDENT", upper if upper in KEYWORDS else value))
            continue
        matched = False
        for operator in ("<->", "->>", "<=", ">=", "<>", "!=", "->"):
            if sql.startswith(operator, index):
                tokens.append(Token("OP", operator))
                index += len(operator)
                matched = True
                break
        if matched:
            continue
        if char in "(),;.*+-/=<>@":
            tokens.append(Token("PUNCT", char))
            index += 1
            continue
        raise SQLSyntaxError(f"unexpected character {char!r}")
    tokens.append(Token("EOF", ""))
    return tokens


@dataclass(frozen=True)
class Star:
    qualifier: str | None = None


@dataclass(frozen=True)
class Literal:
    value: object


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


@dataclass(frozen=True)
class Unary:
    op: str
    operand: object


@dataclass(frozen=True)
class Function:
    name: str
    args: tuple
    distinct: bool = False


@dataclass(frozen=True)
class ListExpr:
    values: tuple


@dataclass(frozen=True)
class TupleExpr:
    values: tuple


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


@dataclass(frozen=True)
class SelectItem:
    expression: object
    alias: str | None = None


@dataclass(frozen=True)
class OrderItem:
    expression: object
    descending: bool = False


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


@dataclass(frozen=True)
class UpdateStatement:
    table: str
    assignments: tuple[tuple[str, object], ...]
    where: object | None = None
    returning: tuple[SelectItem, ...] | None = None


@dataclass(frozen=True)
class DeleteStatement:
    table: str
    where: object | None = None
    returning: tuple[SelectItem, ...] | None = None


@dataclass(frozen=True)
class ColumnDef:
    name: str
    data_type: str
    primary_key: bool = False
    not_null: bool = False


@dataclass(frozen=True)
class CreateTableStatement:
    table: str
    columns: tuple[ColumnDef, ...]
    if_not_exists: bool = False


@dataclass(frozen=True)
class DropTableStatement:
    table: str
    if_exists: bool = False


@dataclass(frozen=True)
class PragmaStatement:
    name: str
    table: str | None = None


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


class Parser:
    def __init__(
        self,
        tokens: list[Token],
        dialect: str | Dialect | SqlAdapter | None = None,
    ):
        self.tokens = tokens
        self.adapter = resolve_sql_adapter(dialect)
        self.dialect = self.adapter.dialect
        self.index = 0

    def peek(self, offset: int = 0) -> Token:
        return self.tokens[min(self.index + offset, len(self.tokens) - 1)]

    def advance(self) -> Token:
        token = self.peek()
        self.index += 1
        return token

    def match(self, kind: str, value: str | None = None) -> Token | None:
        token = self.peek()
        if token.kind == kind and (value is None or token.value.upper() == value.upper()):
            return self.advance()
        return None

    def match_keyword(self, value: str) -> bool:
        return self.match("KEYWORD", value) is not None

    def expect(self, kind: str, value: str | None = None) -> Token:
        token = self.match(kind, value)
        if token is None:
            found = self.peek()
            raise SQLSyntaxError(f"expected {value or kind}, found {found.value or found.kind}")
        return token

    def expect_keyword(self, value: str) -> Token:
        token = self.match_keyword(value)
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
        if token.kind == "KEYWORD" and token.value == "INSERT":
            return self.parse_insert()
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
        raise SQLSyntaxError(f"unsupported statement: {token.value or token.kind}")

    def parse_create(self) -> CreateTableStatement:
        self.expect_keyword("CREATE")
        if not self.match_keyword("TABLE"):
            raise SQLSyntaxError("only CREATE TABLE is supported")
        if not self.adapter.supports_create_table():
            raise SQLSyntaxError(
                "CREATE TABLE is only supported by the sqlite dialect"
            )
        if_not_exists = False
        if self.match_keyword("IF"):
            self.expect_keyword("NOT")
            self.expect_keyword("EXISTS")
            if_not_exists = True
        table = self.parse_identifier()
        self.expect("PUNCT", "(")
        columns = []
        table_key = None
        while True:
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
                if len(names) != 1:
                    raise SQLSyntaxError(
                        "composite primary keys are not supported"
                    )
                if table_key is not None:
                    raise SQLSyntaxError("table has more than one primary key")
                table_key = names[0]
            else:
                name = self.parse_identifier()
                data_type = self.parse_type_name()
                primary_key = False
                not_null = False
                while not (
                    self.peek().kind == "PUNCT"
                    and self.peek().value in (",", ")")
                ):
                    if self.match_keyword("PRIMARY"):
                        self.expect_keyword("KEY")
                        primary_key = True
                    elif self.match_keyword("NOT"):
                        self.expect_keyword("NULL")
                        not_null = True
                    else:
                        token = self.peek()
                        raise SQLSyntaxError(
                            f"unsupported column constraint: "
                            f"{token.value or token.kind}"
                        )
                columns.append(ColumnDef(name, data_type, primary_key, not_null))
            if self.match("PUNCT", ","):
                continue
            self.expect("PUNCT", ")")
            break
        if not columns:
            raise SQLSyntaxError("CREATE TABLE needs at least one column")
        if table_key is not None:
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
        return CreateTableStatement(table, tuple(columns), if_not_exists)

    def parse_pragma(self) -> PragmaStatement:
        self.expect_keyword("PRAGMA")
        if not self.adapter.supports_pragma():
            raise SQLSyntaxError(
                "PRAGMA is only supported by the sqlite dialect"
            )
        name = self.parse_identifier()
        table = None
        if self.match("PUNCT", "("):
            table = self.parse_pragma_target()
            self.expect("PUNCT", ")")
        elif self.match("PUNCT", "="):
            table = self.parse_pragma_target()
        return PragmaStatement(name, table)

    def parse_pragma_target(self) -> str:
        token = self.peek()
        if token.kind == "STRING":
            self.advance()
            return token.value
        return self.parse_identifier()

    def parse_drop(self) -> DropTableStatement:
        self.expect_keyword("DROP")
        if not self.match_keyword("TABLE"):
            raise SQLSyntaxError("only DROP TABLE is supported")
        if not self.adapter.supports_drop_table():
            raise SQLSyntaxError(
                "DROP TABLE is only supported by the sqlite dialect"
            )
        if_exists = False
        if self.match_keyword("IF"):
            self.expect_keyword("EXISTS")
            if_exists = True
        return DropTableStatement(self.parse_identifier(), if_exists)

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
        if self.match_keyword("RECURSIVE"):
            raise SQLSyntaxError("recursive CTEs are not supported")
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
            ctes.append(CTE(name, columns, select))
            if not self.match("PUNCT", ","):
                break
        statement = self._parse_statement()
        if not isinstance(statement, SelectStatement):
            raise SQLSyntaxError("WITH is only supported for SELECT")
        return replace(statement, ctes=tuple(ctes))

    def parse_insert(self) -> InsertStatement:
        self.expect_keyword("INSERT")
        replace_existing = False
        on_conflict = None
        if self.match_keyword("OR"):
            if not self.adapter.supports_insert_or():
                raise SQLSyntaxError("INSERT OR is only supported by the sqlite dialect")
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
        self.expect_keyword("VALUES")
        rows = []
        while True:
            self.expect("PUNCT", "(")
            values = []
            if not self.match("PUNCT", ")"):
                while True:
                    values.append(self.parse_expression())
                    if not self.match("PUNCT", ","):
                        break
                self.expect("PUNCT", ")")
            rows.append(tuple(values))
            if not self.match("PUNCT", ","):
                break
        conflict_columns = None
        conflict_assignments = ()
        if self.match_keyword("ON"):
            if not self.adapter.supports_on_conflict():
                raise SQLSyntaxError(
                    "ON CONFLICT is only supported by the sqlite dialect"
                )
            self.expect_keyword("CONFLICT")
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
                    name = self.parse_identifier()
                    self.expect("PUNCT", "=")
                    assignments.append((name, self.parse_expression()))
                    if not self.match("PUNCT", ","):
                        break
                conflict_assignments = tuple(assignments)
                on_conflict = "update"
            else:
                raise SQLSyntaxError("ON CONFLICT requires DO NOTHING or DO UPDATE")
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
        )

    def parse_update(self) -> UpdateStatement:
        self.expect_keyword("UPDATE")
        table = self.parse_identifier()
        self.expect_keyword("SET")
        assignments = []
        while True:
            name = self.parse_identifier()
            self.expect("PUNCT", "=")
            assignments.append((name, self.parse_expression()))
            if not self.match("PUNCT", ","):
                break
        where = None
        if self.match_keyword("WHERE"):
            where = self.parse_expression()
        returning = self.parse_returning()
        self.match("PUNCT", ";")
        return UpdateStatement(table, tuple(assignments), where, returning)

    def parse_delete(self) -> DeleteStatement:
        self.expect_keyword("DELETE")
        self.expect_keyword("FROM")
        table = self.parse_identifier()
        where = None
        if self.match_keyword("WHERE"):
            where = self.parse_expression()
        returning = self.parse_returning()
        self.match("PUNCT", ";")
        return DeleteStatement(table, where, returning)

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

    def parse_select(self) -> SelectStatement:
        self.expect_keyword("SELECT")
        distinct = self.match_keyword("DISTINCT")
        if self.match_keyword("ALL"):
            pass
        items = self.parse_select_items()
        table = None
        from_item = None
        if self.match_keyword("FROM"):
            from_item = self.parse_from_item()
            if isinstance(from_item, TableRef):
                table = from_item.name
        where = None
        if self.match_keyword("WHERE"):
            where = self.parse_expression()
        group_by: list[object] = []
        if self.match_keyword("GROUP"):
            self.expect_keyword("BY")
            while True:
                group_by.append(self.parse_expression())
                if not self.match("PUNCT", ","):
                    break
        having = None
        if self.match_keyword("HAVING"):
            having = self.parse_expression()
        order: list[OrderItem] = []
        if self.match_keyword("ORDER"):
            self.expect_keyword("BY")
            while True:
                expression = self.parse_expression()
                descending = False
                if self.match_keyword("DESC"):
                    descending = True
                else:
                    self.match_keyword("ASC")
                order.append(OrderItem(expression, descending))
                if not self.match("PUNCT", ","):
                    break
        limit = None
        offset = None
        if self.match_keyword("LIMIT"):
            first = self.parse_expression()
            if self.dialect.limit_offset_comma and self.match("PUNCT", ","):
                offset = first
                limit = self.parse_expression()
            else:
                limit = first
        if self.match_keyword("OFFSET"):
            offset = self.parse_expression()
        self.match("PUNCT", ";")
        return SelectStatement(
            table,
            tuple(items),
            distinct,
            where,
            tuple(order),
            limit,
            offset,
            tuple(group_by),
            having,
            from_item,
        )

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
        if self.match("PUNCT", "("):
            select = self._parse_statement()
            if not isinstance(select, SelectStatement):
                raise SQLSyntaxError("subquery in FROM must be a SELECT")
            self.expect("PUNCT", ")")
            alias = self.parse_relation_alias(required=True)
            return SubqueryRef(select, alias)
        name = self.parse_identifier()
        alias = self.parse_relation_alias()
        return TableRef(name, alias or name.split(".")[-1])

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
            alias = None
            if self.match_keyword("AS"):
                alias = self.parse_identifier()
            elif self.peek().kind == "IDENT" and self.peek().value.upper() not in CLAUSE_KEYWORDS:
                alias = self.parse_identifier()
            items.append(SelectItem(expression, alias))
            if not self.match("PUNCT", ","):
                break
        return items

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
            nxt = self.expect("IDENT")
            value += "." + (nxt.value if nxt.quoted else nxt.value.lower())
        return value

    def parse_expression(self, min_precedence: int = 0):
        if self.match_keyword("NOT"):
            left = Unary("NOT", self.parse_expression(3))
        else:
            left = self.parse_unary()
        precedence = {
            "OR": 1,
            "AND": 2,
            "=": 3,
            "!=": 3,
            "<>": 3,
            "<": 3,
            "<=": 3,
            ">": 3,
            ">=": 3,
            "LIKE": 3,
            "IN": 3,
            "BETWEEN": 3,
            "<->": 3,
            "+": 4,
            "-": 4,
            "*": 5,
            "/": 5,
        }
        while True:
            token = self.peek()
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
            if op == "IN":
                self.expect("PUNCT", "(")
                if self.peek().kind == "KEYWORD" and self.peek().value in ("SELECT", "WITH"):
                    select = self._parse_statement()
                    if not isinstance(select, SelectStatement):
                        raise SQLSyntaxError("IN subquery must be a SELECT")
                    self.expect("PUNCT", ")")
                    left = Binary("IN", left, SubqueryExpr(select))
                    continue
                values = []
                if not self.match("PUNCT", ")"):
                    while True:
                        values.append(self.parse_expression())
                        if not self.match("PUNCT", ","):
                            break
                    self.expect("PUNCT", ")")
                left = Binary("IN", left, ListExpr(tuple(values)))
                continue
            if op == "BETWEEN":
                low = self.parse_expression(level + 1)
                self.expect_keyword("AND")
                high = self.parse_expression(level + 1)
                left = Binary("BETWEEN", left, TupleExpr((low, high)))
                continue
            right = self.parse_expression(level + 1)
            left = Binary(op, left, right)
        if self.match_keyword("IS"):
            negate = self.match_keyword("NOT")
            self.expect_keyword("NULL")
            left = Unary("IS NOT NULL" if negate else "IS NULL", left)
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
        return self.parse_primary()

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

    def parse_primary(self):
        token = self.peek()
        if token.kind == "KEYWORD" and token.value == "CASE":
            return self.parse_case()
        if self.match("PUNCT", "*"):
            return Star()
        if token.kind == "NUMBER":
            self.advance()
            return Literal(float(token.value) if any(c in token.value for c in ".eE") else int(token.value))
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
        if token.kind == "KEYWORD" and token.value in ("TRUE", "FALSE", "NULL"):
            self.advance()
            return Literal({"TRUE": True, "FALSE": False, "NULL": None}[token.value])
        if token.kind in ("IDENT", "KEYWORD"):
            name = self.parse_identifier()
            if self.match("PUNCT", "("):
                distinct = self.match_keyword("DISTINCT")
                args = []
                if not self.match("PUNCT", ")"):
                    while True:
                        args.append(self.parse_expression())
                        if not self.match("PUNCT", ","):
                            break
                    self.expect("PUNCT", ")")
                return Function(name, tuple(args), distinct)
            return ColumnRef(name)
        if self.match("PUNCT", "("):
            if self.peek().kind == "KEYWORD" and self.peek().value in ("SELECT", "WITH"):
                select = self._parse_statement()
                if not isinstance(select, SelectStatement):
                    raise SQLSyntaxError("subquery must be a SELECT")
                self.expect("PUNCT", ")")
                return SubqueryExpr(select)
            expression = self.parse_expression()
            self.expect("PUNCT", ")")
            return expression
        raise SQLSyntaxError(f"unexpected token {token.value or token.kind}")


def parse(sql: str, dialect: str | Dialect | SqlAdapter | None = None):
    adapter = resolve_sql_adapter(dialect)
    return Parser(tokenize(sql, adapter), adapter).parse()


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
