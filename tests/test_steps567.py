"""Resolver, chunking and embeddings checks, including PostgreSQL transactions."""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest
from psycopg import Connection
from psycopg.rows import TupleRow

from codeintel.chunking import make_chunks
from codeintel.embeddings import index_with_embeddings
from codeintel.index.db import register_repository
from codeintel.index.resolver import resolve_repository
from codeintel.index.writer import write_file
from codeintel.parsing.python_parser import parse_python
from codeintel.scanner import FileRecord, scan_repository


FIXTURE = Path(__file__).resolve().parent / "fixtures" / "sample_repo"


def test_resolver_fixture(db: Connection[TupleRow]) -> None:
    repo = register_repository(db, FIXTURE)
    for file in scan_repository(FIXTURE).files:
        write_file(db, repo, file, parse_python(file))
    for _ in range(2):
        resolve_repository(db, repo)
        rows = db.execute(
            """SELECT f.rel_path,r.start_line,r.resolution,s.qualified_name
               FROM symbol_refs r JOIN files f ON f.id=r.file_id
               LEFT JOIN symbols s ON s.id=r.target_symbol_id
               WHERE f.repo_id=%s ORDER BY f.rel_path,r.start_line""",
            (repo,),
        ).fetchall()
        assert rows == [
            ("shop/checkout.py", 7, "import_resolved", "shop.pricing.calculate_total"),
            ("shop/receipt.py", 7, "import_resolved", "shop.pricing.calculate_total"),
            ("shop/receipt.py", 11, "name_match", "shop.checkout.Checkout.quote"),
        ]


def test_exact_dynamic_and_ambiguous_calls(
    db: Connection[TupleRow], tmp_path: Path
) -> None:
    content = b"""def target():
    pass
def caller():
    target()
    getattr(obj, 'run')()
    obj.run()
class A:
    def run(self): pass
class B:
    def run(self): pass
"""
    file = FileRecord("sample.py", content, sha256(content).hexdigest(), 10)
    repo = register_repository(db, tmp_path)
    write_file(db, repo, file, parse_python(file))
    resolve_repository(db, repo)
    rows = dict(db.execute("SELECT target_name,resolution FROM symbol_refs").fetchall())
    assert rows["target"] == "exact"
    assert rows["getattr(obj, 'run')"] == "unresolved"
    assert rows["obj.run"] == "unresolved"


def test_chunks_cover_symbols_and_split_large_lines() -> None:
    for file in scan_repository(FIXTURE).files:
        parsed = parse_python(file)
        chunks = list(make_chunks(file, parsed.symbols))
        assert len(chunks) == len(parsed.symbols)
        for chunk, symbol in zip(chunks, parsed.symbols, strict=True):
            assert (chunk.start_line, chunk.end_line) == (
                symbol.start_line,
                symbol.end_line,
            )
            assert file.path in chunk.content
    content = (
        b"def processPayment():\n    value = '" + b"x" * 80 + b"'\n    return value\n"
    )
    file = FileRecord("long.py", content, "", 3)
    chunks = list(make_chunks(file, parse_python(file).symbols, budget=24))
    assert len(chunks) > 2
    bodies = [chunk.content.split("\n", 1)[1] for chunk in chunks]
    assert all(len(body) <= 24 for body in bodies)
    assert set(range(1, 4)) == {
        n for c in chunks for n in range(c.start_line, c.end_line + 1)
    }
    assert all("process Payment" in chunk.search_text for chunk in chunks)


class FakeProvider:
    name = "test-vector"
    version = "1"

    def __init__(self) -> None:
        self.count = 0
        self.fail = False

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.count += len(texts)
        if self.fail:
            raise RuntimeError("Simulated provider failure")
        return [[1.0] + [0.0] * 383 for _ in texts]


def test_vector_reuse_and_rollback(db: Connection[TupleRow]) -> None:
    repo = register_repository(db, FIXTURE)
    provider = FakeProvider()
    file = next(
        f for f in scan_repository(FIXTURE).files if f.path == "shop/pricing.py"
    )
    assert index_with_embeddings(db, repo, file, parse_python(file), provider) == 1
    assert index_with_embeddings(db, repo, file, parse_python(file), provider) == 0
    assert provider.count == 1
    before = db.execute("SELECT content_sha256,embedding::text FROM chunks").fetchall()
    changed = replace(
        file,
        content=file.content.replace(b"price * quantity", b"price + quantity"),
        sha256="1" * 64,
    )
    provider.fail = True
    with pytest.raises(RuntimeError):
        index_with_embeddings(db, repo, changed, parse_python(changed), provider)
    assert (
        db.execute("SELECT content_sha256,embedding::text FROM chunks").fetchall()
        == before
    )
    provider.version = "2"
    with pytest.raises(ValueError, match="Incompatible embedding"):
        index_with_embeddings(db, repo, file, parse_python(file), provider)
