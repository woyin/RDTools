"""JR-U05: RQL error types. Every failure carries a source position."""

from __future__ import annotations


class RqlError(Exception):
    """A parse or compile failure with a 0-based ``position`` in the query text."""

    def __init__(self, message: str, position: int):
        super().__init__(message)
        self.message = message
        self.position = position
