"""Pin the SQL tokenizer's stream for the shapes the fast paths touch.

The tokenizer is the largest single cost of a literal-heavy statement, so it
gained three fast paths: comment prefixes are gated on the first character,
multi-character operators are dispatched by first character, and identifiers,
numbers, and simple string literals are scanned with a regex or ``str.find``
instead of a per-character loop. These tests lock the resulting stream, the
dialect differences, and the error for a character that no branch consumes.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from mycelium_ext.adapters.sql.parser import (
    Parser,
    SQLSyntaxError,
    Token,
    parse,
    tokenize,
)


def kinds(sql: str, dialect: str | None = None) -> list[tuple[str, str]]:
    return [(token.kind, token.value) for token in tokenize(sql, dialect=dialect)]


def test_multi_character_operators_win_over_their_prefixes() -> None:
    sql = "SELECT a <-> b, c <=> d, e <= f, g <> h, i <@ j, k ->> l, m -> n, " \
          "o >= p, q != r, s @> t, u || v, w #>> x, y #> z"
    values = [value for kind, value in kinds(sql) if kind == "OP"]
    assert values == [
        "<->",
        "<=>",
        "<=",
        "<>",
        "<@",
        "->>",
        "->",
        ">=",
        "!=",
        "@>",
        "||",
        "#>>",
        "#>",
    ]


@pytest.mark.parametrize("char", ["#", "|", "!"])
def test_operator_lead_in_that_matches_nothing_raises(char: str) -> None:
    with pytest.raises(SQLSyntaxError, match="unexpected character"):
        kinds(f"SELECT {char}")


@pytest.mark.parametrize("sql", ["SELECT #x", "SELECT |x", "SELECT !x", "SELECT ~x"])
def test_unconsumed_character_never_spins(sql: str) -> None:
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        future = pool.submit(tokenize, sql)
        with pytest.raises(SQLSyntaxError):
            future.result(timeout=5)
    finally:
        pool.shutdown(wait=False)


def test_punctuation_and_whitespace() -> None:
    assert kinds("  (,;.*+-/= < > @% ) ") == [
        ("PUNCT", "("),
        ("PUNCT", ","),
        ("PUNCT", ";"),
        ("PUNCT", "."),
        ("PUNCT", "*"),
        ("PUNCT", "+"),
        ("PUNCT", "-"),
        ("PUNCT", "/"),
        ("PUNCT", "="),
        ("PUNCT", "<"),
        ("PUNCT", ">"),
        ("PUNCT", "@"),
        ("PUNCT", "%"),
        ("PUNCT", ")"),
        ("EOF", ""),
    ]


def test_numbers_keep_their_spelling() -> None:
    assert kinds("SELECT 1, 1.5, 1.5e-3, .5, 1e10, 1.2.3") == [
        ("KEYWORD", "SELECT"),
        ("NUMBER", "1"),
        ("PUNCT", ","),
        ("NUMBER", "1.5"),
        ("PUNCT", ","),
        ("NUMBER", "1.5e-3"),
        ("PUNCT", ","),
        ("NUMBER", ".5"),
        ("PUNCT", ","),
        ("NUMBER", "1e10"),
        ("PUNCT", ","),
        ("NUMBER", "1.2.3"),
        ("EOF", ""),
    ]


def test_a_non_decimal_digit_still_becomes_a_number_token() -> None:
    assert kinds("SELECT \u00b2") == [
        ("KEYWORD", "SELECT"),
        ("NUMBER", "\u00b2"),
        ("EOF", ""),
    ]


def test_string_literal_fast_path_matches_the_escape_path() -> None:
    assert kinds("SELECT 'ab', 'a''b', 'a,b)c'") == [
        ("KEYWORD", "SELECT"),
        ("STRING", "ab"),
        ("PUNCT", ","),
        ("STRING", "a'b"),
        ("PUNCT", ","),
        ("STRING", "a,b)c"),
        ("EOF", ""),
    ]


def test_unterminated_string_literal_raises() -> None:
    with pytest.raises(SQLSyntaxError, match="unterminated string literal"):
        kinds("SELECT 'x")


def test_backslash_escapes_are_mysql_only() -> None:
    assert kinds("SELECT 'a\\'b'", dialect="mysql") == [
        ("KEYWORD", "SELECT"),
        ("STRING", "a'b"),
        ("EOF", ""),
    ]
    with pytest.raises(SQLSyntaxError, match="unterminated string literal"):
        kinds("SELECT 'a\\'b'", dialect="postgres")


def test_like_wildcards_keep_their_backslash() -> None:
    assert kinds("SELECT 'a\\%b', 'c\\_d'", dialect="mysql") == [
        ("KEYWORD", "SELECT"),
        ("STRING", "a\\%b"),
        ("PUNCT", ","),
        ("STRING", "c\\_d"),
        ("EOF", ""),
    ]


def test_quoted_identifiers_collapse_a_doubled_quote() -> None:
    assert kinds('SELECT "a""b"', dialect="postgres") == [
        ("KEYWORD", "SELECT"),
        ("IDENT", 'a"b'),
        ("EOF", ""),
    ]
    assert kinds("SELECT `a``b`", dialect="mysql") == [
        ("KEYWORD", "SELECT"),
        ("IDENT", "a`b"),
        ("EOF", ""),
    ]
    with pytest.raises(SQLSyntaxError, match="unterminated quoted identifier"):
        kinds('SELECT "a')


def test_comments_are_skipped_and_unterminated_blocks_raise() -> None:
    assert kinds("SELECT /* a */ 1 -- b\n, 2") == [
        ("KEYWORD", "SELECT"),
        ("NUMBER", "1"),
        ("PUNCT", ","),
        ("NUMBER", "2"),
        ("EOF", ""),
    ]
    with pytest.raises(SQLSyntaxError, match="unterminated block comment"):
        kinds("SELECT /* a")
    assert kinds("SELECT 1 # c", dialect="mysql") == [
        ("KEYWORD", "SELECT"),
        ("NUMBER", "1"),
        ("EOF", ""),
    ]
    with pytest.raises(SQLSyntaxError, match="unexpected character"):
        kinds("SELECT 1 # c", dialect="postgres")


def test_parameters() -> None:
    assert kinds("SELECT $1, $2", dialect="postgres") == [
        ("KEYWORD", "SELECT"),
        ("PARAM", "1"),
        ("PUNCT", ","),
        ("PARAM", "2"),
        ("EOF", ""),
    ]
    assert kinds("SELECT ?12, ?", dialect="sqlite") == [
        ("KEYWORD", "SELECT"),
        ("PARAM", "12"),
        ("PUNCT", ","),
        ("PARAM", "13"),
        ("EOF", ""),
    ]
    assert kinds("SELECT :name", dialect="mysql") == [
        ("KEYWORD", "SELECT"),
        ("NAMED_PARAM", "name"),
        ("EOF", ""),
    ]
    assert kinds("SELECT a ?& b, c ?| d", dialect="postgres") == [
        ("KEYWORD", "SELECT"),
        ("IDENT", "a"),
        ("OP", "?&"),
        ("IDENT", "b"),
        ("PUNCT", ","),
        ("IDENT", "c"),
        ("OP", "?|"),
        ("IDENT", "d"),
        ("EOF", ""),
    ]
    with pytest.raises(SQLSyntaxError, match="expected a positional parameter"):
        kinds("SELECT $ ")


def test_keywords_fold_case_and_identifiers_keep_it() -> None:
    assert kinds("select Foo FROM bar") == [
        ("KEYWORD", "SELECT"),
        ("IDENT", "Foo"),
        ("KEYWORD", "FROM"),
        ("IDENT", "bar"),
        ("EOF", ""),
    ]


def test_identifiers_may_contain_underscore_and_dollar() -> None:
    assert kinds("SELECT a1_$b FROM t") == [
        ("KEYWORD", "SELECT"),
        ("IDENT", "a1_$b"),
        ("KEYWORD", "FROM"),
        ("IDENT", "t"),
        ("EOF", ""),
    ]


def test_a_literal_that_ends_an_argument_list_parses() -> None:
    statement = parse("INSERT INTO dims (id, name) VALUES ('a,1)', 'b'), ('c', 'd')")
    assert statement.rows[0][0].value == "a,1)"


def test_peek_clamps_past_the_end() -> None:
    instance = Parser(tokenize("SELECT 1"))
    assert instance.peek().kind == "KEYWORD"
    assert instance.peek(99) == Token("EOF", "")
    while instance.peek().kind != "EOF":
        instance.advance()
    assert instance.peek(0).kind == "EOF"
    assert instance.peek(5).kind == "EOF"


def test_match_compares_keywords_exactly_and_identifiers_by_case() -> None:
    instance = Parser(tokenize("select Foo"))
    assert instance.match("KEYWORD", "SELECT") is not None
    assert instance.match("IDENT", "foo") is not None
    assert instance.match("KEYWORD", "FROM") is None
    assert instance.peek().kind == "EOF"


def test_parse_is_unchanged_for_a_wide_statement() -> None:
    values = ",".join(f"('t{i:05d}','g{i % 3}')" for i in range(200))
    statement = parse(f"INSERT INTO dims (id, grp) VALUES {values}")
    assert len(statement.rows) == 200
    assert statement.rows[-1][0].value == "t00199"
