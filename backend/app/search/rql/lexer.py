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


_PUNCTUATION = {"(": "lparen", ")": "rparen", ",": "comma"}
_VALUE_PATTERNS = (
    (_DURATION_RE, "duration"),
    (_NUMBER_RE, "number"),
    (_IDENT_RE, "ident"),
)


def tokenize(text: str) -> list[Token]:
    """Tokenize text; raise :class:RqlError on any unexpected character."""
    return _Tokenizer(text).run()


class _Tokenizer:
    """Cursor over the query text that emits one token at a time."""

    def __init__(self, text: str) -> None:
        self._text = text
        self._position = 0

    def run(self) -> list[Token]:
        """Scan the whole text, collecting tokens in source order."""
        tokens: list[Token] = []
        while self._position < len(self._text):
            token = self._next_token()
            if token is not None:
                tokens.append(token)
        return tokens

    def _next_token(self) -> Token | None:
        """Emit the token at the cursor, or skip whitespace with None."""
        ch = self._text[self._position]
        if ch.isspace():
            self._position += 1
            return None
        punctuation_kind = _PUNCTUATION.get(ch)
        if punctuation_kind is not None:
            return self._emit(punctuation_kind, ch, advance=1)
        if ch in ("'", '"'):
            return self._string_token(ch)
        value_token = self._value_token()
        if value_token is not None:
            return value_token
        operator_token = self._operator_token()
        if operator_token is not None:
            return operator_token
        raise RqlError(f"无法识别的字符 {ch!r}", self._position)

    def _emit(self, kind: str, value: str, *, advance: int) -> Token:
        """Build a token at the cursor and move the cursor past it."""
        token = Token(kind, value, self._position)
        self._position += advance
        return token

    def _string_token(self, quote: str) -> Token:
        """Emit a quoted string token, or fail on an unterminated quote."""
        end = self._text.find(quote, self._position + 1)
        if end == -1:
            raise RqlError("字符串缺少结束引号", self._position)
        return self._emit(
            "string",
            self._text[self._position + 1 : end],
            advance=end + 1 - self._position,
        )

    def _value_token(self) -> Token | None:
        """Emit a duration, number, or identifier token when one starts here."""
        for pattern, kind in _VALUE_PATTERNS:
            match = pattern.match(self._text, self._position)
            if match:
                return self._emit(
                    kind, match.group(0), advance=match.end() - self._position
                )
        return None

    def _operator_token(self) -> Token | None:
        """Emit a comparison operator token when one starts here."""
        for operator in _OPERATORS:
            if self._text.startswith(operator, self._position):
                return self._emit("op", operator, advance=len(operator))
        return None
