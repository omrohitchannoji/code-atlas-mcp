"""Index a local Python repository for the read-only MCP server."""

import argparse
from dataclasses import dataclass
from pathlib import Path
import sys

from psycopg import Connection
from psycopg.rows import TupleRow

from codeintel.embeddings import LocalBGE, Provider, index_with_embeddings
from codeintel.index.db import connect, migrate, register_repository
from codeintel.index.resolver import affected_files, resolve_repository
from codeintel.index.writer import write_file
from codeintel.parsing.python_parser import PARSER_VERSION, parse_python
from codeintel.scanner import FileRecord, scan_repository


@dataclass(frozen=True)
class FileChanges:
    to_index: list[FileRecord]
    removed: set[str]
    unchanged: int


def _compare_files(records: list[FileRecord], indexed_hashes: dict[str, str]) -> FileChanges:
    """Compare a complete scan with the hashes stored for one repository."""
    scanned_paths = {record.path for record in records}
    to_index = [
        record for record in records if indexed_hashes.get(record.path) != record.sha256
    ]
    return FileChanges(
        to_index=to_index,
        removed=indexed_hashes.keys() - scanned_paths,
        unchanged=len(records) - len(to_index),
    )


def _write_record(
    conn: Connection[TupleRow], repo: int, file: FileRecord, provider: Provider | None
) -> int:
    parsed = parse_python(file)
    if provider is None:
        write_file(conn, repo, file, parsed)
        return 0
    return index_with_embeddings(conn, repo, file, parsed, provider)


def _apply_change(
    conn: Connection[TupleRow],
    repo: int,
    path: str,
    file: FileRecord | None,
    provider: Provider | None,
) -> int:
    """Commit one file change together with the references it affects."""
    with conn.transaction():
        conn.execute("SELECT id FROM repositories WHERE id=%s FOR UPDATE", (repo,))
        selected = affected_files(conn, repo, {path})
        embedded = 0
        if file is None:
            conn.execute("DELETE FROM files WHERE repo_id=%s AND rel_path=%s", (repo, path))
            conn.execute("UPDATE repositories SET indexed_at=now() WHERE id=%s", (repo,))
        else:
            embedded = _write_record(conn, repo, file, provider)
        selected |= affected_files(conn, repo, {path})
        resolve_repository(conn, repo, selected)
    return embedded


def _reindex(
    conn: Connection[TupleRow],
    root: Path,
    records: list[FileRecord],
    *,
    embed: bool,
) -> str:
    with conn.transaction():
        stored = conn.execute(
            """SELECT id,parser_version,embedding_model,embedding_version
               FROM repositories WHERE root_path=%s FOR UPDATE""",
            (str(root),),
        ).fetchone()
        if stored is None:
            repo = register_repository(conn, root)
            parser_version, active_model, active_version = PARSER_VERSION, None, None
        else:
            repo_id, parser_version, active_model, active_version = stored
            repo = int(repo_id)

        use_embeddings = embed or active_model is not None
        model, version = (
            (LocalBGE.name, LocalBGE.version) if use_embeddings else (None, None)
        )
        rebuild = stored is not None and (
            parser_version != PARSER_VERSION
            or (active_model, active_version) != (model, version)
        )
        indexed_hashes: dict[str, str] = dict(
            conn.execute("SELECT rel_path,sha256 FROM files WHERE repo_id=%s", (repo,))
        )
        changes = _compare_files(records, indexed_hashes)
        to_index = records if rebuild else changes.to_index
        provider = LocalBGE() if to_index and use_embeddings else None
        if rebuild:
            # Clear old data and set the new versions together. File commits can
            # then be retried by scanning for missing files on the next run.
            conn.execute("DELETE FROM files WHERE repo_id=%s", (repo,))
        if rebuild or (stored is None and use_embeddings):
            conn.execute(
                """UPDATE repositories SET parser_version=%s, embedding_model=%s,
                   embedding_version=%s, indexed_at=now() WHERE id=%s""",
                (PARSER_VERSION, model, version, repo),
            )

    embedded = 0
    for file in to_index:
        embedded += _apply_change(conn, repo, file.path, file, provider)
    if rebuild:
        return (
            f"Rebuilt index: indexed {len(to_index)} files, removed {len(changes.removed)}, "
            f"embedded {embedded} new chunks."
        )
    for path in sorted(changes.removed):
        _apply_change(conn, repo, path, None, None)
    return (
        f"Reindexed {len(changes.to_index)} files, removed {len(changes.removed)}, "
        f"skipped {changes.unchanged} unchanged, embedded {embedded} new chunks."
    )


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    incremental = argv[:1] == ["reindex"]
    parser = argparse.ArgumentParser(
        prog="python -m codeintel.cli reindex" if incremental else None,
        description="Update the index for changed files." if incremental else __doc__,
        epilog=None if incremental else "Use `reindex ROOT` to update an existing index.",
    )
    parser.add_argument("root", type=Path)
    parser.add_argument(
        "--embed", action="store_true", help="Generate local BGE embeddings"
    )
    args = parser.parse_args(argv[1:] if incremental else argv)
    root = args.root.resolve(strict=True)
    scan = scan_repository(root)
    if incremental and any(item.reason == "unreadable" for item in scan.skipped):
        parser.exit(1, "Reindex stopped: some paths could not be read.\n")
    with connect() as conn:
        migrate(conn)
        if incremental:
            summary = _reindex(conn, root, scan.files, embed=args.embed)
        else:
            repo = register_repository(conn, root)
            active = conn.execute(
                "SELECT embedding_model FROM repositories WHERE id=%s", (repo,)
            ).fetchone()
            active_model = active[0] if active else None
            provider = LocalBGE() if args.embed or active_model else None
            count = sum(_write_record(conn, repo, file, provider) for file in scan.files)
            resolve_repository(conn, repo)
            summary = f"Indexed {len(scan.files)} files; embedded {count} new chunks."
    print(summary)


if __name__ == "__main__":
    main()
