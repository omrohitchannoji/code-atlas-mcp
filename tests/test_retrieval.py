from dataclasses import replace
from pathlib import Path

import pytest
from psycopg import Connection
from psycopg.rows import TupleRow

from codeintel.embeddings import index_with_embeddings
from codeintel.index.db import register_repository
from codeintel.index.resolver import resolve_repository
from codeintel.index.writer import write_file
from codeintel.parsing.python_parser import parse_python
from codeintel.retrieval import SearchHit, query_parameters
from codeintel.retrieval.fusion import fuse_results
from codeintel.retrieval.keyword import search_keyword
from codeintel.retrieval.semantic import SemanticUnavailable, search_semantic
from codeintel.retrieval.structural import find_references, search_structural
from codeintel.scanner import FileRecord, scan_repository


FIXTURE = Path(__file__).resolve().parent / "fixtures" / "sample_repo"


class TestProvider:
    __test__ = False
    name = "controlled-test-vectors"
    version = "1"

    def __init__(self) -> None:
        self.calls = 0

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        # Deliberate vectors test SQL ranking independently of model quality.
        return [
            [1.0, 0.0] + [0.0] * 382
            if "symbol: shop.pricing.calculate_total" in text
            or text == "multiply price"
            else [0.0, 1.0] + [0.0] * 382
            for text in texts
        ]


@pytest.fixture
def indexed(db: Connection[TupleRow]) -> tuple[int, TestProvider]:
    repo = register_repository(db, FIXTURE)
    provider = TestProvider()
    for file in scan_repository(FIXTURE).files:
        index_with_embeddings(db, repo, file, parse_python(file), provider)
    resolve_repository(db, repo)
    return repo, provider


def test_keyword_structural_and_prefixes(
    db: Connection[TupleRow], indexed: tuple[int, TestProvider]
) -> None:
    repo, _ = indexed
    assert search_keyword(db, repo, "calculate total")
    assert (
        search_keyword(db, repo, "calculate_tota")[0].symbol
        == "shop.pricing.calculate_total"
    )
    hits = search_structural(db, repo, "Where is shop.checkout.Checkout.quote defined?")
    assert [(h.path, h.start_line, h.end_line) for h in hits] == [
        ("shop/checkout.py", 5, 7)
    ]
    partial_name = search_structural(db, repo, "Where is Checkout.quote defined?")
    assert partial_name == hits
    assert partial_name[0].explicit_symbol
    assert search_structural(db, repo, "Find `quote` in this repo")[0].explicit_symbol
    assert not search_structural(db, repo, "Where does it calculate a quote?")[0].explicit_symbol
    assert search_keyword(db, repo, "calculate", path_prefix="shop/pricing.py")
    assert search_keyword(db, repo, "calculate", path_prefix="shop/price") == []
    assert search_keyword(db, repo, "calculate", path_prefix="shop/%") == []
    assert search_structural(db, repo, "quote", path_prefix="shop/pricing.py") == []
    assert search_keyword(db, repo, "'; DROP TABLE symbols; --") == []
    assert db.execute("SELECT count(*) FROM symbols").fetchone() == (6,)


def test_semantic_ranking_and_model_boundaries(
    db: Connection[TupleRow], indexed: tuple[int, TestProvider], tmp_path: Path
) -> None:
    repo, provider = indexed
    hits = search_semantic(db, repo, "multiply price", provider)
    assert hits[0].symbol == "shop.pricing.calculate_total"
    assert hits[0].matched_by == ("semantic",)
    assert (
        search_semantic(db, repo, "multiply price", provider, path_prefix="missing")
        == []
    )
    other = register_repository(db, tmp_path)
    assert search_keyword(db, other, "calculate_total") == []
    assert search_structural(db, other, "calculate_total") == []
    assert find_references(db, other, "calculate_total") == []
    with pytest.raises(SemanticUnavailable):
        search_semantic(db, other, "multiply price", provider)
    calls = provider.calls
    provider.version = "different"
    with pytest.raises(ValueError, match="differs"):
        search_semantic(db, repo, "multiply price", provider)
    assert provider.calls == calls
    provider.version = "1"
    db.execute(
        "UPDATE chunks SET embedding_version='different' WHERE symbol_id IN "
        "(SELECT id FROM symbols WHERE qualified_name=%s)",
        ("shop.pricing.calculate_total",),
    )
    assert all(
        h.symbol != "shop.pricing.calculate_total"
        for h in search_semantic(db, repo, "multiply price", provider)
    )
    db.execute("UPDATE chunks SET embedding=NULL")
    with pytest.raises(SemanticUnavailable, match="vectors"):
        search_semantic(db, repo, "multiply price", provider)


def test_references_and_ambiguity(
    db: Connection[TupleRow], indexed: tuple[int, TestProvider]
) -> None:
    repo, _ = indexed
    refs = find_references(db, repo, "shop.pricing.calculate_total")
    assert [(r["path"], r["start_line"], r["resolution"]) for r in refs] == [
        ("shop/checkout.py", 7, "import_resolved"),
        ("shop/receipt.py", 7, "import_resolved"),
    ]
    assert len(find_references(db, repo, "calculate_total", limit=0)) == 1
    assert find_references(db, repo, "quote")[0]["resolution"] == "name_match"
    assert find_references(db, repo, "absent") == []
    content = b"def quote(): pass"
    file = FileRecord("other.py", content, "0" * 64, 1)
    write_file(db, repo, file, parse_python(file))
    with pytest.raises(ValueError, match="Ambiguous"):
        find_references(db, repo, "quote")
    assert find_references(db, repo, "shop.checkout.Checkout.quote")


def test_bad_vectors_and_provider_failure(
    db: Connection[TupleRow],
    indexed: tuple[int, TestProvider],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, provider = indexed
    for vector in ([], [[1.0] * 383], [[0.0] * 384], [[float("nan")] * 384]):
        monkeypatch.setattr(provider, "embed", lambda texts: vector)
        with pytest.raises(ValueError):
            search_semantic(db, repo, "multiply price", provider)

    def fail(texts: list[str]) -> list[list[float]]:
        raise RuntimeError("Internal provider failure")

    monkeypatch.setattr(provider, "embed", fail)
    with pytest.raises(SemanticUnavailable, match="provider unavailable"):
        search_semantic(db, repo, "multiply price", provider)


def test_fusion_consensus_deduplication_and_structural_priority() -> None:
    a = SearchHit("a.py", 1, 5, "a", "source", ("keyword",))
    b = SearchHit("b.py", 1, 5, "b", "source", ("keyword",))
    c = SearchHit("c.py", 1, 5, "c", "source", ("semantic",))
    result = fuse_results([[a, b], [c, replace(b, matched_by=("semantic",))]])
    assert result[0].symbol == "b"
    assert result[0].matched_by == ("keyword", "semantic")
    assert "confidence" not in result[0].as_result(1)
    assert result[0].as_result(1)["rank"] == 1
    assert fuse_results([[a, b], [a, a, a, b]]) == fuse_results([[a, b], [a, b]])
    named = replace(a, start_line=2, end_line=4, matched_by=("structural",))
    result = fuse_results([[a, b], [c, b], [named]])
    assert result[0] == b
    named = replace(named, explicit_symbol=True)
    result = fuse_results([[a, b], [c, b], [named]])
    assert result[0] == named
    assert a not in result
    assert len(fuse_results([[a, b]], limit=0)) == 1
    assert fuse_results([]) == []
    assert len(replace(a, snippet="x" * 10000).as_result(1)["snippet"]) == 2000


def test_generic_structural_matches_do_not_crowd_out_a_callback_definition() -> None:
    generic = [SearchHit(f"tests/hooks_{i}.py", 1, 2, f"tests.hooks_{i}.hook",
                         "", ("structural",)) for i in range(5)]
    expected = SearchHit("models.py", 20, 29, "models.RequestHooksMixin.register_hook",
                         "", ("semantic",))
    assert expected in fuse_results([generic, [expected]], limit=5)


@pytest.mark.parametrize("query", ["", "  ", "x" * 513, "a\x00b"])
def test_invalid_queries(query: str) -> None:
    with pytest.raises(ValueError):
        query_parameters(query, 10)


@pytest.mark.parametrize(
    "prefix", ["../private", "C:/private", "/etc", "a\\..\\b", "a\x00b"]
)
def test_invalid_prefixes(prefix: str) -> None:
    with pytest.raises(ValueError):
        query_parameters("name", 10, prefix)
