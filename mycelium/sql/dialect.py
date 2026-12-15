"""SQL dialect settings shared by the parser and executor.

The engine keeps one logical plan and one storage format. A dialect only
changes the grammar a client may send: identifier quoting, string escapes,
comments, parameter markers, and a few statement forms.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Dialect:
    name: str
    identifier_quotes: tuple[str, ...] = ('"',)
    backslash_escapes: bool = False
    hash_comments: bool = False
    question_params: bool = False
    limit_offset_comma: bool = False
    show_tables: bool = False


POSTGRES = Dialect("postgres")
MYSQL = Dialect(
    "mysql",
    identifier_quotes=("`", '"'),
    backslash_escapes=True,
    hash_comments=True,
    question_params=True,
    limit_offset_comma=True,
    show_tables=True,
)

DIALECTS = {"postgres": POSTGRES, "mysql": MYSQL}
_ALIASES = {"postgresql": POSTGRES, "mariadb": MYSQL}


def get_dialect(value: str | Dialect | None) -> Dialect:
    if isinstance(value, Dialect):
        return value
    if value is None:
        return POSTGRES
    name = str(value).strip().lower()
    dialect = DIALECTS.get(name) or _ALIASES.get(name)
    if dialect is None:
        known = ", ".join(sorted(DIALECTS))
        raise ValueError(f"unknown SQL dialect: {value!r}; expected one of {known}")
    return dialect
