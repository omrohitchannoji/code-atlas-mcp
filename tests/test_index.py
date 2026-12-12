"""Set CODEINTEL_TEST_DB=1 and standard PG* variables for PostgreSQL tests."""

from collections.abc import Iterator
from dataclasses import replace
import os
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.rows import TupleRow
import pytest

from codeintel.index.db import connect, migrate, register_repository
from codeintel.index.writer import write_file
from codeintel.parsing.python_parser import parse_python
from codeintel.scanner import scan_repository


FIXTURE = Path(__file__).resolve().parent / "fixtures" / "sample_repo"


@pytest.fixture
def db() -> Iterator[psycopg.Connection[TupleRow]]:
    if os.getenv("CODEINTEL_TEST_DB") != "1":
        pytest.skip("Set CODEINTEL_TEST_DB=1 to run PostgreSQL integration tests")
    schema = sql.Identifier("test_codeintel_" + uuid4().hex)
    with connect() as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        try:
            conn.execute(sql.SQL("SET search_path TO {}, public").format(schema))
            migrate(conn)
            yield conn
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


def test_repeat_index_and_cascades(db: psycopg.Connection[TupleRow]) -> None:
    migrate(db)
    repo = register_repository(db, FIXTURE)
    assert repo == register_repository(db, FIXTURE)
    for _ in range(2):
        for file in scan_repository(FIXTURE).files:
            write_file(db, repo, file, parse_python(file))
        counts = db.execute("""SELECT (SELECT count(*) FROM files),
            (SELECT count(*) FROM symbols), (SELECT count(*) FROM imports),
            (SELECT count(*) FROM symbol_refs), (SELECT count(*) FROM chunks)""").fetchone()
        assert counts == (5, 6, 3, 3, 0)
        assert db.execute(
            """SELECT parent.name, s.start_line, s.end_line
            FROM symbols s JOIN symbols parent ON parent.id = s.parent_id
            WHERE s.qualified_name = %s""",
            ("shop.checkout.Checkout.quote",),
        ).fetchone() == ("Checkout", 5, 7)
        assert db.execute(
            """SELECT s.name, r.resolution FROM symbol_refs r
            JOIN symbols s ON s.id = r.caller_symbol_id WHERE r.target_name = %s""",
            ("checkout.quote",),
        ).fetchone() == ("preview", "unresolved")
        assert db.execute(
            "SELECT parse_status, parse_error_count FROM files WHERE rel_path = %s",
            ("shop/broken.py",),
        ).fetchone() == ("partial", 1)
    db.execute("DELETE FROM files WHERE rel_path = %s", ("shop/receipt.py",))
    assert db.execute("SELECT count(*) FROM symbol_refs").fetchone() == (1,)


def test_failed_rewrite_rolls_back(db: psycopg.Connection[TupleRow]) -> None:
    repo = register_repository(db, FIXTURE)
    for file in scan_repository(FIXTURE).files:
        write_file(db, repo, file, parse_python(file))
    snapshot = db.execute("SELECT * FROM symbols ORDER BY id").fetchall()
    file = next(
        f for f in scan_repository(FIXTURE).files if f.path == "shop/receipt.py"
    )
    parsed = parse_python(file)
    # Force a database constraint failure after replacing symbols and imports.
    parsed.calls[-1] = replace(parsed.calls[-1], end_line=0)
    with pytest.raises(psycopg.errors.CheckViolation):
        write_file(db, repo, replace(file, sha256="0" * 64), parsed)
    assert db.execute("SELECT * FROM symbols ORDER BY id").fetchall() == snapshot
    assert db.execute(
        "SELECT sha256 FROM files WHERE rel_path = %s", (file.path,)
    ).fetchone() == (file.sha256,)
    assert db.execute("SELECT count(*) FROM symbol_refs").fetchone() == (3,)
