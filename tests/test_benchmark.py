"""Validate the benchmark manifest and recorded observations."""

from benchmark.run import QUESTIONS, Question, collect_results, load_questions
from codeintel.retrieval import SearchHit


def test_load_requests_questions() -> None:
    questions = load_questions(QUESTIONS)
    assert 30 <= len(questions) <= 50
    first = questions[0]
    assert first.query == "Where is Session.prepare_request defined?"
    assert first.path == "src/requests/sessions.py"
    assert (first.start_line, first.end_line) == (457, 498)


def test_collect_results_records_ranked_locations_and_misses() -> None:
    question = Question("Q01", "Find the target", "target.py", "target.run", 3, 9)

    def search(query: str) -> list[SearchHit]:
        assert query == question.query
        return [SearchHit(f"file{i}.py", 3, 9, f"file{i}.func", "source", ("keyword",))
                for i in range(6)]

    keyword, semantic = collect_results([question], {"keyword": search, "semantic": lambda _: []})
    assert keyword["question_id"] == semantic["question_id"] == "Q01"
    assert keyword["mode"] == "keyword" and semantic["mode"] == "semantic"
    assert keyword["latency_ms"] >= 0 and semantic["latency_ms"] >= 0
    assert len(keyword["hits"]) == 5 and semantic["hits"] == []
    assert keyword["hits"][0] == {
        "rank": 1, "path": "file0.py", "symbol": "file0.func", "start_line": 3, "end_line": 9,
    }
