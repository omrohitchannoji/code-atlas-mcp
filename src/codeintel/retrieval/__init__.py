"""Shared evidence returned by the repository search methods."""

from dataclasses import dataclass
from pathlib import PurePosixPath, PureWindowsPath
import re
from typing import Any


@dataclass(frozen=True)
class SearchHit:
    path: str
    start_line: int
    end_line: int
    symbol: str
    snippet: str
    matched_by: tuple[str, ...]
    explicit_symbol: bool = False

    @property
    def location(self) -> tuple[str, int, int]:
        return self.path, self.start_line, self.end_line

    def as_result(self, rank: int) -> dict[str, Any]:
        return {
            "path": self.path,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "symbol": self.symbol[:1024],
            "snippet": "\n".join(self.snippet[:2000].splitlines()[:40]),
            "rank": rank,
            "matched_by": list(self.matched_by),
        }


def query_parameters(query: str, limit: int, path_prefix: str = "") -> dict[str, Any]:
    query = query.strip()
    if not query or len(query) > 512 or "\x00" in query:
        raise ValueError("Expected a query of 1 to 512 characters")
    if (
        PureWindowsPath(path_prefix).anchor
        or ".." in PurePosixPath(path_prefix).parts
        or "\\" in path_prefix
        or ":" in path_prefix
        or "\x00" in path_prefix
    ):
        raise ValueError("Expected a repository-relative path prefix")
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|_+", " ", query)
    return {
        "query": query,
        "words": words,
        "limit": max(1, min(limit, 100)),
        "prefix": path_prefix.rstrip("/"),
    }
