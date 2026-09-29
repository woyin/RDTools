"""JR-M04: fractional-index backlog ranking.

Ranks are plain ASCII strings ordered bytewise. PostgreSQL stores them in a
``COLLATE "C"`` column so index order matches bytewise order; SQLite's BINARY
collation already compares bytewise, so the two databases agree. All helpers
here are pure string functions (no DB access) so they can be property-tested.
"""

from __future__ import annotations

# 62-char ASCII alphabet ordered by code point; '' sorts before everything.
RANK_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_MIN = RANK_ALPHABET[0]
_MAX = RANK_ALPHABET[-1]
_BASE = len(RANK_ALPHABET)

# Ranks longer than this trigger a project rebalance (JR-M04 design: ~64).
RANK_MAX_LENGTH = 64
# Fixed-width integer part used by the backfill and rebalance schemes.
_RANK_WIDTH = 6


def validate_rank(rank: str) -> str:
    """Reject ranks that leave the bytewise-comparable ASCII space."""

    if not all(ch in RANK_ALPHABET for ch in rank):
        raise ValueError("rank must only contain base62 ASCII characters")
    return rank


def _char_to_int(ch: str) -> int:
    return RANK_ALPHABET.index(ch)


def _int_to_char(value: int) -> str:
    return RANK_ALPHABET[value]


def increment(rank: str) -> str:
    """Smallest rank strictly greater than ``rank`` (tail insert)."""

    validate_rank(rank)
    if not rank:
        return _MIN
    stripped = rank.rstrip(_MAX)
    if not stripped:
        # rank is all-max chars; appending MIN yields the next string.
        return rank + _MIN
    head, last = stripped[:-1], stripped[-1]
    return head + _int_to_char(_char_to_int(last) + 1)


def decrement(rank: str) -> str:
    """A minimal-length strict predecessor of ``rank`` ("" when none)."""

    validate_rank(rank)
    if not rank:
        raise ValueError("cannot decrement the empty rank")
    stripped = rank.rstrip(_MIN)
    if not stripped:
        # rank is all-min chars ('0', '00', ...): the next smaller string is
        # the prefix without the last char ('00' -> '0', '0' -> '').
        return rank[:-1]
    head, last = stripped[:-1], stripped[-1]
    return head + _int_to_char(_char_to_int(last) - 1)


def midpoint(before: str | None, after: str | None) -> str:
    """Rank strictly between ``before`` and ``after`` (either side may be None).

    ``before`` is the rank of the preceding item (None = project start),
    ``after`` the rank of the following item (None = project end).
    """

    if before:
        validate_rank(before)
    if after:
        validate_rank(after)
    if before is not None and after is not None and not before < after:
        raise ValueError("midpoint requires before < after")
    if before is None:
        return head_rank(after)
    if after is None:
        return increment(before)
    # Walk positions; a missing digit counts as "just below" on the left
    # (prefix of the other rank) and "just above" on the right.
    pos = 0
    while True:
        left = _char_to_int(before[pos]) if pos < len(before) else -1
        right = _char_to_int(after[pos]) if pos < len(after) else _BASE
        if right - left > 1:
            mid = (left + right) // 2
            result = before[:pos] + _int_to_char(mid)
            if len(result) > RANK_MAX_LENGTH:
                raise ValueError("midpoint exceeded the rank length budget")
            return result
        if left == -1 and right == 0:
            # "after" extends "before" with only MIN digits — no string fits
            # strictly between. Unreachable via increment/head/midpoint, but
            # guarded so a corrupt pair fails loudly instead of mis-ordering.
            raise ValueError("no rank available between the given ranks")
        pos += 1


def head_rank(after: str | None) -> str:
    """Rank strictly smaller than ``after`` (head insert)."""

    if after:
        validate_rank(after)
    if not after:
        return _MIN
    result = decrement(after)
    if not result:
        # "after" is the smallest non-empty rank ('0'): nothing fits before
        # it — the caller (service layer) rebalances and retries.
        raise ValueError("no rank available before the given rank")
    return result


def backfill_rank_at(index: int) -> str:
    """Deterministic fixed-width rank for the n-th item of a project."""

    if index < 0:
        raise ValueError("index must be non-negative")
    chars: list[str] = []
    value = index
    for _ in range(_RANK_WIDTH):
        chars.append(RANK_ALPHABET[value % _BASE])
        value //= _BASE
    if value:
        raise ValueError("backfill index exceeds the rank width")
    return "".join(reversed(chars))


def needs_rebalance(ranks: list[str]) -> bool:
    """True when any rank breaches the length budget (JR-M04 threshold)."""

    return any(len(rank) > RANK_MAX_LENGTH for rank in ranks)
