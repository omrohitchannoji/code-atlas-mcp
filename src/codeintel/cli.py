"""Index a local Python repository for the read-only MCP server."""

import argparse
from pathlib import Path

from codeintel.embeddings import LocalBGE, Provider, index_with_embeddings
from codeintel.index.db import connect, migrate, register_repository
from codeintel.index.resolver import resolve_repository
from codeintel.index.writer import write_file
from codeintel.parsing.python_parser import parse_python
from codeintel.scanner import scan_repository


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument(
        "--embed", action="store_true", help="Generate local BGE embeddings"
    )
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    records = scan_repository(root).files
    count = 0
    with connect() as conn:
        migrate(conn)
        repo = register_repository(conn, root)
        active = conn.execute(
            "SELECT embedding_model FROM repositories WHERE id=%s", (repo,)
        ).fetchone()
        provider: Provider | None = (
            LocalBGE() if args.embed or (active and active[0]) else None
        )
        for file in records:
            parsed = parse_python(file)
            if provider is None:
                write_file(conn, repo, file, parsed)
            else:
                count += index_with_embeddings(conn, repo, file, parsed, provider)
        resolve_repository(conn, repo)
    print(f"Indexed {len(records)} files; embedded {count} new chunks.")


if __name__ == "__main__":
    main()
