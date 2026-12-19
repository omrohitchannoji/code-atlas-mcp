"""Run with python -m codeintel.server REPO_ROOT and PostgreSQL PG* settings."""

import argparse
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path, PureWindowsPath
from tokenize import detect_encoding
from typing import Any, Literal

import psycopg
from mcp.server.fastmcp import FastMCP
from psycopg import Connection
from psycopg.rows import TupleRow

from codeintel.index.db import connect
from codeintel.embeddings import LocalBGE
from codeintel.retrieval import query_parameters
from codeintel.retrieval.fusion import fuse_results
from codeintel.retrieval.keyword import search_keyword
from codeintel.retrieval.semantic import SemanticUnavailable, search_semantic
from codeintel.retrieval.structural import find_references as retrieve_references
from codeintel.retrieval.structural import search_structural
from codeintel.scanner import DEFAULT_MAX_FILE_BYTES


@contextmanager
def _session(root: Path) -> Iterator[tuple[Connection[TupleRow], int]]:
    try:
        with connect() as conn, conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY")
            row = conn.execute(
                "SELECT id FROM repositories WHERE root_path=%s", (str(root),)
            ).fetchone()
            if not row:
                raise ValueError("Repository has not been indexed")
            yield conn, row[0]
    except psycopg.Error:
        raise ValueError("Repository index unavailable") from None


def _path(root: Path, path: str) -> Path:
    parts = PureWindowsPath(path)
    if not path or parts.anchor or ".." in parts.parts or ":" in path or "\x00" in path:
        raise ValueError("Expected a repository-relative path")
    entry = root / path
    resolved = entry.resolve()
    if not resolved.is_relative_to(root) or resolved != entry.absolute():
        raise ValueError("Expected an indexed path inside the repository")
    return resolved


@lru_cache(maxsize=1)
def _embedding_provider() -> LocalBGE:
    try:
        return LocalBGE()
    except Exception:
        raise SemanticUnavailable("Local embedding model unavailable") from None


def create_server(root: Path) -> FastMCP:
    root = root.resolve(strict=True)
    server = FastMCP("code-atlas")

    @server.tool()
    def find_symbol(
        name: str, kind: str | None = None, limit: int = 10
    ) -> list[dict[str, Any]]:
        """Locate a definition by short or qualified name. Return ranked source locations."""
        name = name.strip()
        if not name or len(name) > 512:
            raise ValueError("Expected a symbol name of 1 to 512 characters")
        if kind not in (None, "function", "async_function", "class", "method"):
            raise ValueError("Unsupported symbol kind")
        with _session(root) as (conn, repo):
            rows = conn.execute(
                """WITH candidates AS (
                   SELECT f.rel_path,s.start_line,s.end_line,left(s.qualified_name,1024),
                          left(s.signature,512),s.kind,
                          (s.name=%(n)s OR s.qualified_name=%(n)s) AS exact,
                          similarity(s.name,%(n)s) AS sim
                   FROM symbols s JOIN files f ON f.id=s.file_id
                   WHERE f.repo_id=%(r)s AND (%(k)s::text IS NULL OR s.kind=%(k)s
                     OR (%(k)s='async_function' AND s.is_async))
                     AND (s.name=%(n)s OR s.qualified_name=%(n)s OR s.name %% %(n)s))
                   SELECT * FROM candidates WHERE exact OR NOT EXISTS
                   (SELECT 1 FROM candidates WHERE exact) ORDER BY exact DESC,sim DESC,1,2 LIMIT %(l)s""",
                {"n": name, "k": kind, "r": repo, "l": max(1, min(limit, 25))},
            ).fetchall()
        return [
            dict(
                path=p,
                start_line=a,
                end_line=b,
                qualified_name=q,
                signature=s,
                kind=k,
                rank=i,
                matched_by="exact" if exact else "suggestion",
            )
            for i, (p, a, b, q, s, k, exact, _) in enumerate(rows, 1)
        ]

    @server.tool()
    def read_file(
        path: str, start_line: int = 1, end_line: int | None = None
    ) -> dict[str, Any]:
        """Read numbered lines from an indexed file. Reads at most 400 lines per call."""
        resolved = _path(root, path)
        if start_line < 1 or (end_line is not None and end_line < start_line):
            raise ValueError("Invalid line range")
        rel = resolved.relative_to(root).as_posix()
        with _session(root) as (conn, repo):
            row = conn.execute(
                "SELECT sha256 FROM files WHERE repo_id=%s AND rel_path=%s", (repo, rel)
            ).fetchone()
        if not row:
            raise ValueError("File has not been indexed")
        try:
            with resolved.open("rb") as stream:
                data = stream.read(DEFAULT_MAX_FILE_BYTES + 1)
        except OSError:
            raise ValueError("Indexed file is unavailable") from None
        if len(data) > DEFAULT_MAX_FILE_BYTES or sha256(data).hexdigest() != row[0]:
            raise ValueError("File exceeds the read limit or differs from the index")
        try:
            encoding, _ = detect_encoding(BytesIO(data).readline)
            lines = data.decode(encoding).splitlines()
        except (UnicodeError, SyntaxError, LookupError):
            lines = data.decode("utf-8", "replace").splitlines()
        if start_line > max(1, len(lines)):
            raise ValueError("Start line is past the end of the file")
        end = min(end_line or start_line + 399, start_line + 399, len(lines))
        numbered = []
        remaining = 32000
        truncated = False
        for i in range(start_line, end + 1):
            if not remaining:
                truncated = True
                break
            line = lines[i - 1][:remaining]
            numbered.append({"number": i, "text": line})
            truncated |= len(line) != len(lines[i - 1])
            remaining -= len(line)
        return dict(
            path=rel,
            start_line=start_line,
            end_line=start_line + max(0, len(numbered) - 1),
            total_lines=len(lines),
            lines=numbered,
            truncated=truncated,
        )

    @server.tool()
    def get_file_dependencies(
        path: str,
        direction: Literal["imports", "imported_by"] = "imports",
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """List direct imports or importers. Each location points to an import statement."""
        rel = _path(root, path).relative_to(root).as_posix()
        with _session(root) as (conn, repo):
            file = conn.execute(
                "SELECT id FROM files WHERE repo_id=%s AND rel_path=%s", (repo, rel)
            ).fetchone()
            if not file:
                raise ValueError("File has not been indexed")
            rows = conn.execute(
                """SELECT f.rel_path,i.start_line,i.end_line,left(i.module,512),
                left(i.imported_name,512),dest.rel_path FROM imports i JOIN files f ON f.id=i.file_id
                LEFT JOIN files dest ON i.resolved_file_id=dest.id
                WHERE f.repo_id=%s AND CASE WHEN %s='imports' THEN i.file_id ELSE i.resolved_file_id END=%s
                ORDER BY f.rel_path,i.start_line,i.id LIMIT %s""",
                (repo, direction, file[0], max(1, min(limit, 50))),
            ).fetchall()
        return [
            dict(
                path=p,
                start_line=a,
                end_line=b,
                module=m,
                imported_name=n,
                target_path=t,
                internal=t is not None,
            )
            for p, a, b, m, n, t in rows
        ]

    @server.tool()
    def search_code(
        query: str,
        mode: Literal["hybrid", "keyword", "semantic", "structural"] = "hybrid",
        limit: int = 10,
        path_prefix: str = "",
    ) -> dict[str, Any]:
        """Search code by words, meaning, or symbol names. Returns ranked source evidence.

        Hybrid combines all modes and prioritizes named definitions. Warnings identify
        unavailable semantic search. Use individual modes to compare retrieval behavior.
        """
        query_parameters(query, limit, path_prefix)
        prefix = ""
        if path_prefix:
            relative = _path(root, path_prefix).relative_to(root).as_posix()
            prefix = "" if relative == "." else relative
        warnings: list[str] = []
        modes_used: list[str] = []
        ranked = []
        with _session(root) as (conn, repo):
            if mode in ("hybrid", "keyword"):
                ranked.append(search_keyword(conn, repo, query, 80, prefix))
                modes_used.append("keyword")
            if mode in ("hybrid", "structural"):
                ranked.append(search_structural(conn, repo, query, 80, prefix))
                modes_used.append("structural")
            if mode in ("hybrid", "semantic"):
                try:
                    model = conn.execute(
                        "SELECT embedding_model FROM repositories WHERE id=%s", (repo,)
                    ).fetchone()
                    if not model or model[0] is None:
                        raise SemanticUnavailable("Repository has no embedding model")
                    ranked.append(
                        search_semantic(
                            conn, repo, query, _embedding_provider(), 80, prefix
                        )
                    )
                    modes_used.append("semantic")
                except SemanticUnavailable as exc:
                    if mode == "semantic":
                        raise
                    warnings.append(str(exc))
        hits = fuse_results(ranked, limit)
        return {
            "results": [hit.as_result(i) for i, hit in enumerate(hits, 1)],
            "modes_used": modes_used,
            "warnings": warnings,
        }

    @server.tool()
    def find_references(symbol: str, limit: int = 20) -> list[dict[str, Any]]:
        """Find indexed calls to a symbol, with source locations and resolution labels.

        Prefer a qualified symbol name to avoid ambiguity. name_match indicates a
        candidate method. Unresolved calls cannot be attributed to a definition.
        """
        with _session(root) as (conn, repo):
            return retrieve_references(conn, repo, symbol, max(1, min(limit, 50)))

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    create_server(parser.parse_args().root).run(transport="stdio")


if __name__ == "__main__":
    main()
