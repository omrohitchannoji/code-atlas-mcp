"""Check the scoring rules against rankings with known outcomes."""

from copy import deepcopy

import pytest

from benchmark.run import RankedHit
from benchmark.score import Answer, MODES, Run, score


def _run() -> Run:
    answers: list[Answer] = [
        {"id": f"Q{i}", "path": f"file{i}.py", "symbol": f"file{i}.target",
         "start_line": 5, "end_line": 7}
        for i in range(1, 4)
    ]
    exact: RankedHit = {"rank": 1, "path": "file1.py", "symbol": "file1.target",
                        "start_line": 5, "end_line": 7}
    partial: RankedHit = {"rank": 2, "path": "file2.py", "symbol": "file2.target",
                          "start_line": 5, "end_line": 6}
    return {
        "commit": "commit", "parser_version": "parser", "embedding_model": "model",
        "embedding_version": "1", "top_k": 5, "questions": answers,
        "results": [
            {"mode": mode, "question_id": qid, "latency_ms": latency, "hits": hits}
            for mode in MODES
            for qid, latency, hits in (
                ("Q1", 10.0, [exact]), ("Q2", 20.0, [exact, partial]), ("Q3", 30.0, []),
            )
        ],
    }


def test_score_counts_misses_and_requires_exact_line_bounds() -> None:
    m = score(_run())["hybrid"]
    assert m.recall == pytest.approx(2 / 3)
    assert m.reciprocal_rank == pytest.approx((1 + 1 / 2) / 3)
    assert m.line_accuracy == pytest.approx(1 / 3)
    assert m.chunk_coverage == pytest.approx(1 / 3)
    assert (m.median_ms, m.p95_ms) == (20.0, 30.0)


def test_coverage_combines_adjacent_chunks_only_for_the_expected_symbol() -> None:
    run = _run()
    row = next(row for row in run["results"] if row["mode"] == "hybrid"
               and row["question_id"] == "Q2")
    row["hits"].append({"rank": 3, "path": "file2.py", "symbol": "file2.other",
                        "start_line": 7, "end_line": 7})
    assert score(run)["hybrid"].chunk_coverage == pytest.approx(1 / 3)
    row["hits"][-1]["symbol"] = "file2.target"
    assert score(run)["hybrid"].chunk_coverage == pytest.approx(2 / 3)
    assert score(run)["hybrid"].line_accuracy == pytest.approx(1 / 3)


def test_score_rejects_missing_or_duplicate_observations() -> None:
    run = _run()
    run["results"].append(deepcopy(run["results"][0]))
    with pytest.raises(ValueError, match="one observation"):
        score(run)
    del run["results"][-2:]
    with pytest.raises(ValueError, match="one observation"):
        score(run)
