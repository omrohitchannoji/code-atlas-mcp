"""Database setup. Connections use standard PostgreSQL PG* environment settings."""

from importlib.resources import files
from pathlib import Path

import psycopg
from psycopg import Connection
from psycopg.rows import TupleRow

from codeintel.parsing.python_parser import PARSER_VERSION


def connect(dsn: str = "") -> Connection[TupleRow]:
    return psycopg.connect(dsn, autocommit=True)


def migrate(conn: Connection[TupleRow]) -> None:
    migration = files("codeintel.index").joinpath("migrations", "001_initial.sql")
    with conn.transaction():
        conn.execute(migration.read_text(encoding="utf-8"))


def register_repository(conn: Connection[TupleRow], root: Path) -> int:
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(root)
    row = conn.execute(
        """INSERT INTO repositories (root_path, name, parser_version)
           VALUES (%s, %s, %s)
           ON CONFLICT (root_path) DO UPDATE SET name = EXCLUDED.name
           WHERE repositories.parser_version = EXCLUDED.parser_version
           RETURNING id""",
        (str(root), root.name, PARSER_VERSION),
    ).fetchone()
    if row is None:
        raise ValueError("Parser version changed; rebuild the repository index")
    return int(row[0])
