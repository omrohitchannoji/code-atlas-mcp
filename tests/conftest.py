from collections.abc import Iterator
import os
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.rows import TupleRow
import pytest

from codeintel.index.db import connect, migrate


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
