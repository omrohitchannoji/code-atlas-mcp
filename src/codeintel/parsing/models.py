"""Syntax facts extracted from one scanned Python file."""

from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class Location:
    path: str
    start_line: int
    end_line: int


@dataclass(frozen=True)
class Symbol(Location):
    name: str
    qualified_name: str
    parent: str | None
    kind: Literal["function", "method", "class"]
    is_async: bool
    signature: str
    decorators: tuple[str, ...]
    docstring: str | None


@dataclass(frozen=True)
class Import(Location):
    module: str
    name: str | None
    alias: str | None
    relative_level: int


@dataclass(frozen=True)
class CallSite(Location):
    called_name: str
    caller: str | None


@dataclass
class ParseResult:
    path: str
    parser_version: str
    symbols: list[Symbol] = field(default_factory=list)
    imports: list[Import] = field(default_factory=list)
    calls: list[CallSite] = field(default_factory=list)
    error_count: int = 0

    @property
    def parse_status(self) -> Literal["ok", "partial"]:
        return "partial" if self.error_count else "ok"
