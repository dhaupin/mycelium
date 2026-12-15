"""A deliberately small SQL parser for the read-only PostgreSQL slice.

The parser accepts single-table SELECT, payload predicates, and one vector
ordering form. It is not a PostgreSQL grammar. Unsupported syntax raises a
clear error instead of being silently rewritten.
"""

from __future__ import annotations

from dataclasses import dataclass, field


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
    "EXPLAIN",
    "ANALYZE",
    "VERBOSE",
    "FORMAT",
    "JSON",
}

CLAUSE_KEYWORDS = {
    "FROM",
    "WHERE",
    "GROUP",
    "HAVING",
    "ORDER",
    "LIMIT",
    "OFFSET",
}


def tokenize(sql: str) -> list[Token]:
    tokens: list[Token] = []
    index = 0
    length = len(sql)
    while index < length:
        char = sql[index]
        if char.isspace():
            index += 1
            continue
        if sql.startswith("--", index):
            newline = sql.find("\n", index)
            index = length if newline < 0 else newline + 1
            continue
        if char == "'":
            index += 1
            value = []
            while index < length:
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
        if char == '"':
            index += 1
            value = []
            while index < length:
                if sql[index] == '"':
                    if index + 1 < length and sql[index + 1] == '"':
                        value.append('"')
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
        if char == "$":
            start = index + 1
            index = start
            while index < length and sql[index].isdigit():
                index += 1
            if index == start:
                raise SQLSyntaxError("expected a positional parameter after $")
            tokens.append(Token("PARAM", sql[start:index]))
            continue
        if char == ":":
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
        if char in "(),;.*+-/=<>":
            tokens.append(Token("PUNCT", char))
            index += 1
            continue
        raise SQLSyntaxError(f"unexpected character {char!r}")
    tokens.append(Token("EOF", ""))
    return tokens


@dataclass(frozen=True)
class Star:
    pass


@dataclass(frozen=True)
class Literal:
    value: object


@dataclass(frozen=True)
class Param:
    name: int | str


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


@dataclass(frozen=True)
class InsertStatement:
    table: str
    columns: tuple[str, ...] | None
    rows: tuple[tuple, ...]


@dataclass(frozen=True)
class UpdateStatement:
    table: str
    assignments: tuple[tuple[str, object], ...]
    where: object | None = None


@dataclass(frozen=True)
class DeleteStatement:
    table: str
    where: object | None = None


@dataclass(frozen=True)
class ExplainStatement:
    statement: object
    analyze: bool = False
    verbose: bool = False
    format: str = "text"


@dataclass(frozen=True)
class ShowStatement:
    name: str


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
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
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
            name = self.parse_identifier()
            return ShowStatement(name)
        if token.kind == "KEYWORD" and token.value == "SET":
            self.advance()
            if self.match_keyword("ALL"):
                return SetStatement("all")
            name = self.parse_identifier()
            value = None
            if self.match("PUNCT", "=") or self.match_keyword("TO"):
                value = self.parse_expression()
            return SetStatement(name, value)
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
        raise SQLSyntaxError(f"unsupported statement: {token.value or token.kind}")

    def parse_explain(self) -> ExplainStatement:
        self.expect_keyword("EXPLAIN")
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
        return ExplainStatement(statement, analyze, verbose, output_format)

    def parse_insert(self) -> InsertStatement:
        self.expect_keyword("INSERT")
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
        if self.match_keyword("RETURNING"):
            raise SQLSyntaxError("RETURNING is not supported yet")
        self.match("PUNCT", ";")
        return InsertStatement(table, columns, tuple(rows))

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
        if self.match_keyword("RETURNING"):
            raise SQLSyntaxError("RETURNING is not supported yet")
        self.match("PUNCT", ";")
        return UpdateStatement(table, tuple(assignments), where)

    def parse_delete(self) -> DeleteStatement:
        self.expect_keyword("DELETE")
        self.expect_keyword("FROM")
        table = self.parse_identifier()
        where = None
        if self.match_keyword("WHERE"):
            where = self.parse_expression()
        if self.match_keyword("RETURNING"):
            raise SQLSyntaxError("RETURNING is not supported yet")
        self.match("PUNCT", ";")
        return DeleteStatement(table, where)

    def parse_select(self) -> SelectStatement:
        self.expect_keyword("SELECT")
        distinct = self.match_keyword("DISTINCT")
        if self.match_keyword("ALL"):
            pass
        items = self.parse_select_items()
        table = None
        if self.match_keyword("FROM"):
            table = self.parse_identifier()
            if self.match_keyword("AS"):
                self.parse_identifier()
            elif self.peek().kind == "IDENT" and self.peek().value.upper() not in CLAUSE_KEYWORDS:
                self.advance()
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
            limit = self.parse_expression()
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
        )

    def parse_select_items(self) -> list[SelectItem]:
        if self.match("PUNCT", "*"):
            items = [SelectItem(Star())]
        else:
            items = []
            while True:
                expression = self.parse_expression()
                alias = None
                if self.match_keyword("AS"):
                    alias = self.parse_identifier()
                elif self.peek().kind == "IDENT" and self.peek().value.upper() not in CLAUSE_KEYWORDS:
                    alias = self.parse_identifier()
                items.append(SelectItem(expression, alias))
                if not self.match("PUNCT", ","):
                    break
        if self.match("PUNCT", ","):
            raise SQLSyntaxError("unexpected comma in select list")
        return items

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
        if self.match("PUNCT", "-"):
            return Unary("-", self.parse_unary())
        if self.match("PUNCT", "+"):
            return self.parse_unary()
        return self.parse_primary()

    def parse_primary(self):
        token = self.peek()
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
            expression = self.parse_expression()
            self.expect("PUNCT", ")")
            return expression
        raise SQLSyntaxError(f"unexpected token {token.value or token.kind}")


def parse(sql: str):
    return Parser(tokenize(sql)).parse()


def split_statements(sql: str) -> list[str]:
    statements: list[str] = []
    start = 0
    index = 0
    quote: str | None = None
    while index < len(sql):
        char = sql[index]
        if quote:
            if char == quote:
                if index + 1 < len(sql) and sql[index + 1] == quote:
                    index += 2
                    continue
                quote = None
            index += 1
            continue
        if char in ("'", '"'):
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
