"""Record the top five results and query latency for each retrieval mode."""

import argparse
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import subprocess
from time import perf_counter
from typing import TypedDict

from psycopg import Connection
from psycopg.rows import TupleRow

from codeintel.embeddings import LocalBGE, Provider
from codeintel.index.db import connect
from codeintel.parsing.python_parser import PARSER_VERSION
from codeintel.retrieval import SearchHit
from codeintel.retrieval.fusion import fuse_results
from codeintel.retrieval.keyword import search_keyword
from codeintel.retrieval.semantic import search_semantic
from codeintel.retrieval.structural import search_structural
from codeintel.scanner import scan_repository


COMMIT = "b25c87d7cb8d6a18a37fa12442b5f883f9e41741"
QUESTIONS = Path(__file__).with_name("questions.md")
TOP_K = 5
CANDIDATE_LIMIT = 80  # Match search_code's candidate pool.


@dataclass(frozen=True)
class Question:
    id: str
    query: str
    path: str
    symbol: str
    start_line: int
    end_line: int


class RankedHit(TypedDict):
    rank: int
    path: str
    symbol: str
    start_line: int
    end_line: int


class Observation(TypedDict):
    question_id: str
    mode: str
    latency_ms: float
    hits: list[RankedHit]


def load_questions(path: Path) -> list[Question]:
    questions: list[Question] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("| Q"):
            continue
        qid, query, expected_path, symbol, lines = (
            cell.strip() for cell in line.strip("|").split("|")
        )
        start, end = map(int, lines.split("-"))
        if not query or not expected_path or not symbol or not 1 <= start <= end:
            raise ValueError(f"Incomplete answer key row: {qid}")
        questions.append(
            Question(qid, query.replace("`", ""), expected_path.strip("`"),
                     symbol.strip("`"), start, end)
        )
    if not questions or len({q.id for q in questions}) != len(questions):
        raise ValueError("Expected benchmark questions with unique IDs")
    return questions


def _verify_checkout(root: Path) -> None:
    def git(*args: str) -> str:
        result = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-C", str(root), *args],
            capture_output=True, text=True, check=True, timeout=30,
        )
        return result.stdout.strip()

    if Path(git("rev-parse", "--show-toplevel")).resolve() != root:
        raise ValueError("Pass the Requests repository root")
    if git("rev-parse", "HEAD") != COMMIT or git("status", "--porcelain"):
        raise ValueError(f"Use a clean Requests checkout at {COMMIT}")


def _indexed_repository(conn: Connection[TupleRow], root: Path, provider: Provider) -> int:
    row = conn.execute(
        """SELECT id,parser_version,embedding_model,embedding_version FROM repositories
           WHERE root_path=%s""",
        (str(root),),
    ).fetchone()
    if row is None or row[1:] != (PARSER_VERSION, provider.name, provider.version):
        raise ValueError("Index the pinned checkout with the current parser and --embed first")
    repo = int(row[0])
    scan = scan_repository(root)
    hashes: dict[str, str] = dict(
        conn.execute("SELECT rel_path,sha256 FROM files WHERE repo_id=%s", (repo,))
    )
    if any(path.reason == "unreadable" for path in scan.skipped) or hashes != {
        file.path: file.sha256 for file in scan.files
    }:
        raise ValueError("The indexed files differ from the checkout; run reindex first")
    return repo


def collect_results(
    questions: Sequence[Question], searches: dict[str, Callable[[str], list[SearchHit]]]
) -> list[Observation]:
    results: list[Observation] = []
    for question in questions:
        for mode, search in searches.items():
            start = perf_counter()
            hits = search(question.query)
            latency_ms = (perf_counter() - start) * 1000
            results.append({
                "question_id": question.id,
                "mode": mode,
                "latency_ms": latency_ms,
                "hits": [
                    {"rank": rank, "path": hit.path, "symbol": hit.symbol,
                     "start_line": hit.start_line, "end_line": hit.end_line}
                    for rank, hit in enumerate(hits[:TOP_K], 1)
                ],
            })
    return results


def _searches(
    conn: Connection[TupleRow], repo: int, provider: Provider
) -> dict[str, Callable[[str], list[SearchHit]]]:
    def keyword(query: str) -> list[SearchHit]:
        return search_keyword(conn, repo, query, CANDIDATE_LIMIT)

    def structural(query: str) -> list[SearchHit]:
        return search_structural(conn, repo, query, CANDIDATE_LIMIT)

    def semantic(query: str) -> list[SearchHit]:
        return search_semantic(conn, repo, query, provider, CANDIDATE_LIMIT)

    return {
        "keyword": lambda q: fuse_results([keyword(q)], TOP_K),
        "semantic": lambda q: fuse_results([semantic(q)], TOP_K),
        "structural": lambda q: fuse_results([structural(q)], TOP_K),
        "hybrid": lambda q: fuse_results([keyword(q), structural(q), semantic(q)], TOP_K),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Path to the indexed Requests checkout")
    parser.add_argument("--output", type=Path, required=True, help="Path for the JSON results")
    args = parser.parse_args()
    try:
        root = args.root.resolve(strict=True)
        output = args.output.resolve()
        if output.is_relative_to(root) or output == QUESTIONS.resolve() or output.exists():
            raise ValueError("Give a new output path outside the Requests checkout")
        _verify_checkout(root)
        questions = load_questions(QUESTIONS)
        provider = LocalBGE()
        with connect() as conn, conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            repo = _indexed_repository(conn, root, provider)
            results = collect_results(questions, _searches(conn, repo, provider))
        payload = {
            "commit": COMMIT,
            "parser_version": PARSER_VERSION,
            "embedding_model": provider.name,
            "embedding_version": provider.version,
            "top_k": TOP_K,
            "questions": [asdict(question) for question in questions],
            "results": results,
        }
        with output.open("x", encoding="utf-8") as file:
            json.dump(payload, file, indent=2)
            file.write("\n")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Benchmark stopped: {exc}\n")


if __name__ == "__main__":
    main()
