"""JR-U05: RQL parser — hand-written recursive descent, no dependencies.

Grammar (whitespace-insensitive, keywords case-insensitive)::

    query    := expr ( "ORDER" "BY" orderitem ("," orderitem)* )?
    expr     := or
    or       := and ( "OR" and )*
    and      := not ( "AND" not )*
    not      := "NOT" not | primary
    primary  := "(" expr ")" | comparison
    comparison
             := FIELD op value_list
              | FIELD [ "NOT" ] "IN" "(" value_list ")"
              | FIELD "IS" [ "NOT" ] "EMPTY"
    op       := "=" | "!=" | "~" | "!~" | ">" | ">=" | "<" | "<="
    value    := string | number | duration | function | bareword
    function := IDENT "(" [ arg ("," arg)* ] ")"
    arg      := string | number | duration | bareword

Every error is an :class:`RqlError` carrying the 0-based source position.
"""

from __future__ import annotations

from dataclasses import dataclass, field as dc_field

from app.search.rql.errors import RqlError
from app.search.rql.fields import RQL_FIELDS
from app.search.rql.lexer import Token, tokenize

_KEYWORDS = {"AND", "OR", "NOT", "IN", "IS", "EMPTY", "ORDER", "BY", "ASC", "DESC"}


# --- AST nodes ---------------------------------------------------------------


@dataclass(frozen=True)
class Function:
    name: str  # canonical lowercase name
    args: tuple[str | float | Function, ...]
    position: int


@dataclass(frozen=True)
class Comparison:
    field: str
    op: str  # = != ~ !~ > >= < <= in not_in is_empty is_not_empty
    values: tuple[str | float | Function, ...]
    position: int  # position of the field token


@dataclass(frozen=True)
class And:
    parts: tuple[object, ...]
    position: int


@dataclass(frozen=True)
class Or:
    parts: tuple[object, ...]
    position: int


@dataclass(frozen=True)
class Not:
    part: object
    position: int


@dataclass(frozen=True)
class OrderItem:
    field: str
    desc: bool
    position: int


@dataclass(frozen=True)
class Query:
    where: object | None  # None matches everything
    order: list[OrderItem] = dc_field(default_factory=list)


# --- parser ------------------------------------------------------------------


class _Parser:
    def __init__(self, text: str):
        self.text = text
        self.tokens = tokenize(text)
        self.pos = 0

    # helpers -------------------------------------------------

    def _peek(self, offset: int = 0) -> Token | None:
        idx = self.pos + offset
        return self.tokens[idx] if idx < len(self.tokens) else None

    def _is_keyword(self, token: Token | None, word: str) -> bool:
        return token is not None and token.kind == "ident" and token.value.upper() == word

    def _error(self, message: str, token: Token | None) -> RqlError:
        position = token.position if token is not None else len(self.text)
        return RqlError(message, position)

    def _next(self) -> Token:
        token = self._peek()
        if token is None:
            raise RqlError("查询意外结束", len(self.text))
        self.pos += 1
        return token

    def _expect_keyword(self, word: str) -> Token:
        token = self._peek()
        if token is None or not self._is_keyword(token, word):
            raise self._error(f"期望关键字 {word}", token)
        self.pos += 1
        return token

    # grammar -------------------------------------------------

    def parse(self) -> Query:
        if not self.tokens:
            raise RqlError("查询为空", 0)
        where = self._parse_or()
        order: list[OrderItem] = []
        if self._is_keyword(self._peek(), "ORDER"):
            self._next()
            self._expect_keyword("BY")
            order.append(self._parse_order_item())
            while (nxt := self._peek()) is not None and nxt.kind == "comma":
                self._next()
                order.append(self._parse_order_item())
        trailing = self._peek()
        if trailing is not None:
            raise self._error("查询末尾有多余内容", trailing)
        return Query(where=where, order=order)

    def _parse_order_item(self) -> OrderItem:
        token = self._next()
        if token.kind != "ident" or token.value not in RQL_FIELDS:
            raise self._error(f"未知字段 {token.value}", token)
        desc = False
        if self._is_keyword(self._peek(), "ASC"):
            self._next()
        elif self._is_keyword(self._peek(), "DESC"):
            self._next()
            desc = True
        return OrderItem(field=token.value, desc=desc, position=token.position)

    def _parse_or(self):
        parts = [self._parse_and()]
        while self._is_keyword(self._peek(), "OR"):
            self._next()
            parts.append(self._parse_and())
        if len(parts) == 1:
            return parts[0]
        return Or(parts=tuple(parts), position=parts[0].position)

    def _parse_and(self):
        parts = [self._parse_not()]
        while self._is_keyword(self._peek(), "AND"):
            self._next()
            parts.append(self._parse_not())
        if len(parts) == 1:
            return parts[0]
        return And(parts=tuple(parts), position=parts[0].position)

    def _parse_not(self):
        if self._is_keyword(self._peek(), "NOT"):
            token = self._next()
            return Not(part=self._parse_not(), position=token.position)
        return self._parse_primary()

    def _parse_primary(self):
        token = self._peek()
        if token is None:
            raise RqlError("查询意外结束", len(self.text))
        if token.kind == "lparen":
            self._next()
            inner = self._parse_or()
            closing = self._next()
            if closing.kind != "rparen":
                raise self._error("缺少右括号", closing)
            return inner
        if token.kind != "ident":
            raise self._error(f"期望字段名，得到 {token.value}", token)
        if token.value.upper() in _KEYWORDS:
            raise self._error(f"期望字段名，得到关键字 {token.value}", token)
        if token.value not in RQL_FIELDS:
            raise self._error(f"未知字段 {token.value}", token)
        return self._parse_comparison()

    def _parse_comparison(self) -> Comparison:
        field_token = self._next()
        op_token = self._peek()
        if op_token is None:
            raise RqlError("比较缺少运算符", len(self.text))

        if self._is_keyword(op_token, "IS"):
            return self._parse_is_empty(field_token)

        negate = False
        cursor = op_token
        if self._is_keyword(cursor, "NOT"):
            self._next()
            negate = True
            cursor = self._peek()
        if self._is_keyword(cursor, "IN"):
            return self._parse_in_list(field_token, negate=negate)
        if negate:
            raise self._error("NOT 后只允许 IN", cursor)

        return self._parse_operator(field_token, op_token)

    def _parse_is_empty(self, field_token: Token) -> Comparison:
        """Parse an IS [NOT] EMPTY comparison after the field token."""
        self._next()
        nxt = self._peek()
        if self._is_keyword(nxt, "NOT"):
            self._next()
            empty_token = self._peek()
            if not self._is_keyword(empty_token, "EMPTY"):
                raise self._error("期望 EMPTY", empty_token)
            self._next()
            return Comparison(field=field_token.value, op="is_not_empty", values=(), position=field_token.position)
        if not self._is_keyword(nxt, "EMPTY"):
            raise self._error("期望 EMPTY", nxt)
        self._next()
        return Comparison(field=field_token.value, op="is_empty", values=(), position=field_token.position)

    def _parse_in_list(self, field_token: Token, *, negate: bool) -> Comparison:
        """Parse the operand of [NOT] IN after the IN keyword."""
        self._next()
        # IN may take either a parenthesized list or a set-valued
        # function (sprint IN openSprints()).
        follow = self._peek(offset=1)
        current = self._peek()
        op = "not_in" if negate else "in"
        if (
            current is not None
            and current.kind == "ident"
            and follow is not None
            and follow.kind == "lparen"
        ):
            return Comparison(
                field=field_token.value,
                op=op,
                values=(self._parse_value(),),
                position=field_token.position,
            )
        lparen = self._next()
        if lparen.kind != "lparen":
            raise self._error("IN 后需要左括号", lparen)
        values = [self._parse_value()]
        while (nxt := self._peek()) is not None and nxt.kind == "comma":
            self._next()
            values.append(self._parse_value())
        rparen = self._next()
        if rparen.kind != "rparen":
            raise self._error("IN 列表缺少右括号", rparen)
        return Comparison(
            field=field_token.value,
            op=op,
            values=tuple(values),
            position=field_token.position,
        )

    def _parse_operator(self, field_token: Token, op_token: Token) -> Comparison:
        """Parse the operator and single value of a comparison."""
        if op_token.kind != "op":
            raise self._error("比较缺少运算符", op_token)
        self._next()
        if op_token.value in (">", ">=", "<", "<="):
            value = self._parse_value()
            return Comparison(field=field_token.value, op=op_token.value, values=(value,), position=field_token.position)
        if op_token.value in ("=", "!=", "~", "!~"):
            value = self._parse_value()
            return Comparison(field=field_token.value, op=op_token.value, values=(value,), position=field_token.position)
        raise self._error(f"不支持的运算符 {op_token.value}", op_token)

    def _parse_value(self) -> str | float | Function:
        token = self._next()
        if token.kind in ("string", "duration", "number"):
            return token.value
        if token.kind != "ident":
            raise self._error(f"期望值，得到 {token.value}", token)
        nxt = self._peek()
        if nxt is not None and nxt.kind == "lparen":
            self._next()
            args: list[str | float | Function] = []
            if (nxt := self._peek()) is not None and nxt.kind != "rparen":
                args.append(self._parse_value())
                while (comma := self._peek()) is not None and comma.kind == "comma":
                    self._next()
                    args.append(self._parse_value())
            closing = self._next()
            if closing.kind != "rparen":
                raise self._error("函数缺少右括号", closing)
            return Function(name=token.value.lower(), args=tuple(args), position=token.position)
        if token.value.upper() in _KEYWORDS:
            raise self._error(f"期望值，得到关键字 {token.value}", token)
        return token.value


def parse(text: str) -> Query:
    """Parse an RQL query string into a :class:`Query` AST."""
    return _Parser(text).parse()
