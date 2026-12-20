"""Incremental resolution must agree with a complete resolution pass."""

from hashlib import sha256
from pathlib import Path

from psycopg import Connection
from psycopg.rows import TupleRow
import pytest

from codeintel.index.db import register_repository
from codeintel.index.resolver import affected_files, resolve_repository
from codeintel.index.writer import write_file
from codeintel.parsing.python_parser import parse_python
from codeintel.scanner import FileRecord


def store(conn: Connection[TupleRow], repo: int, path: str, source: str) -> int:
    content = source.encode()
    file = FileRecord(path, content, sha256(content).hexdigest(), len(source.splitlines()))
    return write_file(conn, repo, file, parse_python(file))


def edges(conn: Connection[TupleRow]) -> list[tuple[object, ...]]:
    return conn.execute(
        """SELECT f.rel_path,r.start_line,r.resolution,s.qualified_name
           FROM symbol_refs r JOIN files f ON f.id=r.file_id
           LEFT JOIN symbols s ON s.id=r.target_symbol_id
           ORDER BY f.rel_path,r.start_line,r.id"""
    ).fetchall()


@pytest.mark.parametrize("operation", ["add", "rename", "delete"])
def test_import_changes(
    db: Connection[TupleRow], tmp_path: Path, operation: str
) -> None:
    repo = register_repository(db, tmp_path)
    importer = store(db, repo, "caller.py", "from target import run\ndef call(): run()")
    untouched = store(db, repo, "other.py", "import external\ndef call(): external.run()")
    if operation != "add":
        store(db, repo, "target.py", "def run(): pass")
    resolve_repository(db, repo)
    before = db.execute(
        "SELECT id,xmin::text FROM symbol_refs WHERE file_id=%s", (untouched,)
    ).fetchall()
    imports_before = db.execute(
        "SELECT id,xmin::text FROM imports WHERE file_id=%s", (untouched,)
    ).fetchall()
    selected = affected_files(db, repo, {"target.py"})
    if operation == "delete":
        db.execute("DELETE FROM files WHERE repo_id=%s AND rel_path=%s", (repo, "target.py"))
    else:
        name = "renamed" if operation == "rename" else "run"
        store(db, repo, "target.py", f"def {name}(): pass")
    selected |= affected_files(db, repo, {"target.py"})
    assert importer in selected
    assert untouched not in selected
    resolve_repository(db, repo, selected)
    incremental = edges(db)
    assert incremental[0][2] == ("import_resolved" if operation == "add" else "unresolved")
    assert before == db.execute(
        "SELECT id,xmin::text FROM symbol_refs WHERE file_id=%s", (untouched,)
    ).fetchall()
    assert imports_before == db.execute(
        "SELECT id,xmin::text FROM imports WHERE file_id=%s", (untouched,)
    ).fetchall()
    resolve_repository(db, repo)
    assert edges(db) == incremental


def test_method_ambiguity_and_deletion(db: Connection[TupleRow], tmp_path: Path) -> None:
    repo = register_repository(db, tmp_path)
    caller = store(db, repo, "caller.py", "def call(obj): obj.run()")
    store(db, repo, "one.py", "class One:\n    def run(self): pass")
    resolve_repository(db, repo)
    assert edges(db)[0][2] == "name_match"
    selected = affected_files(db, repo, {"two.py"})
    store(db, repo, "two.py", "class Two:\n    def run(self): pass")
    selected |= affected_files(db, repo, {"two.py"})
    assert caller in selected
    resolve_repository(db, repo, selected)
    assert edges(db)[0][2] == "unresolved"
    selected = affected_files(db, repo, {"two.py"})
    db.execute("DELETE FROM files WHERE repo_id=%s AND rel_path=%s", (repo, "two.py"))
    selected |= affected_files(db, repo, {"two.py"})
    resolve_repository(db, repo, selected)
    assert edges(db)[0][2] == "name_match"
    incremental = edges(db)
    resolve_repository(db, repo)
    assert edges(db) == incremental


def test_scoped_resolution_isolation(db: Connection[TupleRow], tmp_path: Path) -> None:
    repo = register_repository(db, tmp_path)
    local = store(db, repo, "local.py", "def run(): pass\ndef call(): run()")
    other_root = tmp_path / "other"
    other_root.mkdir()
    other_repo = register_repository(db, other_root)
    other = store(db, other_repo, "local.py", "def run(): pass\ndef call(): run()")
    assert affected_files(db, repo, {"local.py"}) == {local}
    assert affected_files(db, repo, set()) == set()
    resolve_repository(db, repo, set())
    assert all(row[2] == "unresolved" for row in edges(db))
    resolve_repository(db, repo, {local, other})
    assert db.execute(
        "SELECT resolution FROM symbol_refs WHERE file_id=%s", (other,)
    ).fetchone() == ("unresolved",)
    assert db.execute(
        "SELECT resolution FROM symbol_refs WHERE file_id=%s", (local,)
    ).fetchone() == ("exact",)


@pytest.mark.parametrize(
    ("caller_path", "source", "target_path"),
    [
        ("pkg/caller.py", "from .target import run as go\ndef call(): go()", "pkg/target.py"),
        ("caller.py", "import pkg.target as t\ndef call(): t.run()", "src/pkg/target.py"),
    ],
)
def test_import_aliases_and_replaced_symbol_ids(
    db: Connection[TupleRow], tmp_path: Path, caller_path: str, source: str, target_path: str
) -> None:
    repo = register_repository(db, tmp_path)
    caller = store(db, repo, caller_path, source)
    store(db, repo, target_path, "def run(): return 1")
    resolve_repository(db, repo)
    old_target = db.execute(
        "SELECT target_symbol_id FROM symbol_refs WHERE file_id=%s", (caller,)
    ).fetchone()
    selected = affected_files(db, repo, {target_path})
    store(db, repo, target_path, "def run(): return 2")
    selected |= affected_files(db, repo, {target_path})
    assert caller in selected
    resolve_repository(db, repo, selected)
    assert db.execute(
        "SELECT target_symbol_id FROM symbol_refs WHERE file_id=%s", (caller,)
    ).fetchone() != old_target
    assert edges(db)[0][2] == "import_resolved"
    incremental = edges(db)
    resolve_repository(db, repo)
    assert edges(db) == incremental
