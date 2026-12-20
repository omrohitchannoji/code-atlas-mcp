"""Exercise the indexing commands against an isolated PostgreSQL schema."""

from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path
from shutil import copytree

from psycopg import Connection
from psycopg.rows import TupleRow
import pytest

from codeintel import cli
from codeintel.scanner import ScanResult, SkippedPath


FIXTURE = Path(__file__).parent / "fixtures" / "sample_repo"


class FakeEmbedding:
    name = "test-model"
    version = "v1"

    def __init__(self, inputs: list[str]) -> None:
        self.inputs = inputs

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.inputs.extend(texts)
        return [[float(sha256(text.encode()).digest()[0]) + 1.0] * 384 for text in texts]


@pytest.fixture
def embedding_inputs(db: Connection[TupleRow], monkeypatch: pytest.MonkeyPatch) -> list[str]:
    inputs: list[str] = []

    class TestProvider(FakeEmbedding):
        def __init__(self) -> None:
            super().__init__(inputs)

    monkeypatch.setattr(cli, "connect", lambda: nullcontext(db))
    monkeypatch.setattr(cli, "LocalBGE", TestProvider)
    return inputs


def _snapshot(db: Connection[TupleRow], root: Path) -> list[list[TupleRow]]:
    """Compare indexed content and links independently of generated IDs."""
    queries = (
        """SELECT f.rel_path, to_jsonb(f) - 'id' - 'repo_id'
           FROM files f WHERE f.repo_id=(SELECT id FROM repositories WHERE root_path=%s)
           ORDER BY 1,2""",
        """SELECT f.rel_path, to_jsonb(s) - 'id' - 'file_id' - 'parent_id', p.qualified_name
           FROM symbols s JOIN files f ON f.id=s.file_id
           LEFT JOIN symbols p ON p.id=s.parent_id
           WHERE f.repo_id=(SELECT id FROM repositories WHERE root_path=%s) ORDER BY 1,2,3""",
        """SELECT f.rel_path, to_jsonb(i) - 'id' - 'file_id' - 'resolved_file_id', t.rel_path
           FROM imports i JOIN files f ON f.id=i.file_id
           LEFT JOIN files t ON t.id=i.resolved_file_id
           WHERE f.repo_id=(SELECT id FROM repositories WHERE root_path=%s) ORDER BY 1,2,3""",
        """SELECT f.rel_path, to_jsonb(r) - 'id' - 'file_id' - 'caller_symbol_id'
                  - 'target_symbol_id', s.qualified_name, t.qualified_name, t.start_line
           FROM symbol_refs r JOIN files f ON f.id=r.file_id
           LEFT JOIN symbols s ON s.id=r.caller_symbol_id
           LEFT JOIN symbols t ON t.id=r.target_symbol_id
           WHERE f.repo_id=(SELECT id FROM repositories WHERE root_path=%s)
           ORDER BY 1,2,3,4,5""",
        """SELECT f.rel_path, to_jsonb(c) - 'id' - 'file_id' - 'symbol_id', s.qualified_name
           FROM chunks c JOIN files f ON f.id=c.file_id LEFT JOIN symbols s ON s.id=c.symbol_id
           WHERE f.repo_id=(SELECT id FROM repositories WHERE root_path=%s) ORDER BY 1,2,3""",
    )
    return [db.execute(query, (str(root.resolve()),)).fetchall() for query in queries]


def _file_rows(db: Connection[TupleRow]) -> dict[str, tuple[object, ...]]:
    return {
        path: (file_id, revision)
        for path, file_id, revision in db.execute("SELECT rel_path,id,xmin::text FROM files")
    }


def _imports(db: Connection[TupleRow], path: str) -> list[TupleRow]:
    return db.execute(
        """SELECT i.id,i.xmin::text FROM imports i JOIN files f ON f.id=i.file_id
           WHERE f.rel_path=%s ORDER BY i.id""",
        (path,),
    ).fetchall()


def test_reindex_matches_clean_rebuild(
    db: Connection[TupleRow], tmp_path: Path, embedding_inputs: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = copytree(FIXTURE, tmp_path / "incremental")
    cli.main([str(root), "--embed"])
    rows = _file_rows(db)
    importer = _imports(db, "shop/checkout.py")
    (root / "unrelated.py").write_text("import external\nexternal.run()\n", encoding="utf-8")
    cli.main(["reindex", str(root)])
    unrelated = _imports(db, "unrelated.py")
    assert unrelated
    embedding_inputs.clear()
    capsys.readouterr()

    pricing = root / "shop" / "pricing.py"
    pricing.write_bytes(b"\n" + pricing.read_bytes())
    cli.main(["reindex", str(root)])
    assert "Reindexed 1 files" in capsys.readouterr().out
    assert embedding_inputs == []  # Line numbers moved, but chunk content stayed the same.
    after = _file_rows(db)
    assert {path for path in rows if after[path] != rows[path]} == {"shop/pricing.py"}
    assert importer and _imports(db, "shop/checkout.py") != importer
    assert _imports(db, "unrelated.py") == unrelated

    cli.main(["reindex", str(root)])
    assert "Reindexed 0 files" in capsys.readouterr().out
    assert _file_rows(db) == after and embedding_inputs == []

    clean_edit = copytree(root, tmp_path / "clean_edit")
    cli.main([str(clean_edit), "--embed"])
    assert _snapshot(db, root) == _snapshot(db, clean_edit)
    db.execute("DELETE FROM repositories WHERE root_path=%s", (str(clean_edit.resolve()),))
    embedding_inputs.clear()

    pricing.unlink()
    (root / "helper.py").write_text("def added():\n    return 4\n", encoding="utf-8")
    cli.main(["reindex", str(root)])
    assert "Reindexed 1 files, removed 1" in capsys.readouterr().out
    assert len(embedding_inputs) == 1
    assert "shop/pricing.py" not in _file_rows(db)
    assert db.execute(
        """SELECT DISTINCT resolution,target_symbol_id FROM symbol_refs
           WHERE target_name LIKE '%calculate_total'"""
    ).fetchall() == [("unresolved", None)]

    clean = copytree(root, tmp_path / "clean")
    cli.main([str(clean), "--embed"])
    assert _snapshot(db, root) == _snapshot(db, clean)


@pytest.mark.parametrize("change", ["parser", "model", "model version", "enable embeddings"])
def test_version_change_rebuilds_unchanged_files(
    db: Connection[TupleRow], tmp_path: Path, embedding_inputs: list[str],
    capsys: pytest.CaptureFixture[str], change: str,
) -> None:
    (tmp_path / "example.py").write_text("def example():\n    return 1\n", encoding="utf-8")
    args = [str(tmp_path)]
    cli.main(args if change == "enable embeddings" else [*args, "--embed"])
    old_rows = _file_rows(db)
    embedding_inputs.clear()
    capsys.readouterr()

    if change == "parser":
        db.execute("UPDATE repositories SET parser_version=%s", ("old-parser",))
    elif change == "model":
        db.execute("UPDATE repositories SET embedding_model=%s", ("old-model",))
        db.execute("UPDATE chunks SET embedding_model=%s", ("old-model",))
    elif change == "model version":
        db.execute("UPDATE repositories SET embedding_version=%s", ("old-version",))
        db.execute("UPDATE chunks SET embedding_version=%s", ("old-version",))

    cli.main(["reindex", *args, "--embed"] if change == "enable embeddings" else ["reindex", *args])
    assert "Rebuilt index: indexed 1 files" in capsys.readouterr().out
    assert _file_rows(db)["example.py"][0] != old_rows["example.py"][0]
    assert len(embedding_inputs) == 1
    assert db.execute(
        "SELECT parser_version,embedding_model,embedding_version FROM repositories"
    ).fetchall() == [(cli.PARSER_VERSION, FakeEmbedding.name, FakeEmbedding.version)]
    assert db.execute(
        "SELECT embedding_model,embedding_version,embedding IS NOT NULL FROM chunks"
    ).fetchall() == [(FakeEmbedding.name, FakeEmbedding.version, True)]


def test_reindex_rejects_incomplete_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scan = ScanResult(skipped=[SkippedPath("unreadable", "unreadable")])
    monkeypatch.setattr(cli, "scan_repository", lambda _: scan)

    def connect() -> Connection[TupleRow]:
        pytest.fail("An incomplete scan must stop before connecting to PostgreSQL")

    monkeypatch.setattr(cli, "connect", connect)
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["reindex", str(tmp_path)])
    assert exit_info.value.code == 1
