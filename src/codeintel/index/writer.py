"""Replace one file's index in one PostgreSQL transaction."""

from pathlib import Path, PurePosixPath, PureWindowsPath

from psycopg import Connection
from psycopg.rows import TupleRow

from codeintel.parsing.models import ParseResult, Symbol
from codeintel.scanner import FileRecord


def _owning_id(
    owners: dict[str, list[tuple[Symbol, int]]], name: str | None, line: int
) -> int | None:
    if name is None:
        return None
    for symbol, symbol_id in reversed(owners.get(name, [])):
        if symbol.start_line <= line <= symbol.end_line:
            return symbol_id
    raise ValueError("Enclosing symbol missing from parse result")


def _insert_facts(
    conn: Connection[TupleRow], file_id: int, parsed: ParseResult
) -> None:
    owners: dict[str, list[tuple[Symbol, int]]] = {}
    for symbol in parsed.symbols:
        parent = _owning_id(owners, symbol.parent, symbol.start_line)
        row = conn.execute(
            """INSERT INTO symbols (file_id, parent_id, name, qualified_name, kind,
                   is_async, signature, docstring, decorators, start_line, end_line)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            (
                file_id,
                parent,
                symbol.name,
                symbol.qualified_name,
                symbol.kind,
                symbol.is_async,
                symbol.signature,
                symbol.docstring,
                list(symbol.decorators),
                symbol.start_line,
                symbol.end_line,
            ),
        ).fetchone()
        assert row is not None
        owners.setdefault(symbol.qualified_name, []).append((symbol, row[0]))
    with conn.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO imports (file_id, module, imported_name, alias,
                   relative_level, start_line, end_line) VALUES (%s,%s,%s,%s,%s,%s,%s)""",
            [
                (
                    file_id,
                    item.module,
                    item.name,
                    item.alias,
                    item.relative_level,
                    item.start_line,
                    item.end_line,
                )
                for item in parsed.imports
            ],
        )
        cursor.executemany(
            """INSERT INTO symbol_refs (file_id, caller_symbol_id, target_name,
                   start_line, end_line) VALUES (%s,%s,%s,%s,%s)""",
            [
                (
                    file_id,
                    _owning_id(owners, call.caller, call.start_line),
                    call.called_name,
                    call.start_line,
                    call.end_line,
                )
                for call in parsed.calls
            ],
        )


def write_file(
    conn: Connection[TupleRow], repo_id: int, file: FileRecord, parsed: ParseResult
) -> int:
    """Keep a stable file ID while replacing its metadata and dependent rows."""
    path = PurePosixPath(file.path)
    if (
        file.path != parsed.path
        or PureWindowsPath(file.path).anchor
        or "\\" in file.path
        or ".." in path.parts
        or path.suffix != ".py"
    ):
        raise ValueError("Expected a matching repository-relative Python path")
    with conn.transaction():
        repo = conn.execute(
            "SELECT root_path, parser_version FROM repositories WHERE id = %s FOR UPDATE",
            (repo_id,),
        ).fetchone()
        if repo is None or repo[1] != parsed.parser_version:
            raise ValueError("Unknown repository or incompatible parser version")
        root = Path(repo[0]).resolve()
        if not (root / path).resolve().is_relative_to(root):
            raise ValueError("File path escapes repository")
        parts = path.with_suffix("").parts
        module = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        row = conn.execute(
            """INSERT INTO files (repo_id, rel_path, module_name, sha256, line_count,
                   parse_status, parse_error_count) VALUES (%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (repo_id, rel_path) DO UPDATE SET
                   sha256 = EXCLUDED.sha256, line_count = EXCLUDED.line_count,
                   parse_status = EXCLUDED.parse_status, parse_error_count = EXCLUDED.parse_error_count
               RETURNING id""",
            (
                repo_id,
                file.path,
                module,
                file.sha256,
                file.line_count,
                parsed.parse_status,
                parsed.error_count,
            ),
        ).fetchone()
        assert row is not None
        file_id = int(row[0])
        conn.execute("DELETE FROM chunks WHERE file_id = %s", (file_id,))
        conn.execute("DELETE FROM imports WHERE file_id = %s", (file_id,))
        conn.execute("DELETE FROM symbol_refs WHERE file_id = %s", (file_id,))
        conn.execute("DELETE FROM symbols WHERE file_id = %s", (file_id,))
        _insert_facts(conn, file_id, parsed)
        conn.execute(
            "UPDATE repositories SET indexed_at = now() WHERE id = %s", (repo_id,)
        )
    return file_id
