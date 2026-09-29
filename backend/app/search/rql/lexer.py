"""JR-U05: RQL lexer — a small tokenizer with source positions.

The lexer is deliberately tiny: identifiers, numbers, durations
(``-7d``), strings, commas, parentheses and the comparison operators.
Everything is case preserved; keyword recognition happens in the parser
so bareword values may freely collide with keywords (e.g. a label named
``order``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.search.rql.errors import RqlError

_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_DURATION_RE = re.compile(r"[+-]?\d+d")
_OPERATORS = ("!~", "!=", ">=", "<=", "=", "~", ">", "<")


@dataclass(frozen=True)
class Token:
    kind: str  # ident | number | string | duration | op | lparen | rparen | comma
    value: str
    position: int


def tokenize(text: str) -> list[Token]:
    """Tokenize ``text``; raise :class:`RqlError` on any unexpected character."""
    tokens: list[Token] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "(":
            tokens.append(Token("lparen", ch, i))
            i += 1
            continue
        if ch == ")":
            tokens.append(Token("rparen", ch, i))
            i += 1
            continue
        if ch == ",":
            tokens.append(Token("comma", ch, i))
            i += 1
            continue
        if ch in ("'", '"'):
            end = text.find(ch, i + 1)
            if end == -1:
                raise RqlError("字符串缺少结束引号", i)
            tokens.append(Token("string", text[i + 1 : end], i))
            i = end + 1
            continue
        matched = False
        for pattern, kind in (
            (_DURATION_RE, "duration"),
            (_NUMBER_RE, "number"),
            (_IDENT_RE, "ident"),
        ):
            m = pattern.match(text, i)
            if m:
                tokens.append(Token(kind, m.group(0), i))
                i = m.end()
                matched = True
                break
        if matched:
            continue
        for op in _OPERATORS:
            if text.startswith(op, i):
                tokens.append(Token("op", op, i))
                i += len(op)
                matched = True
                break
        if matched:
            continue
        raise RqlError(f"无法识别的字符 {ch!r}", i)
    return tokens
