"""Turn recorded benchmark observations into a Markdown comparison table."""

import argparse
from dataclasses import dataclass
import json
from math import ceil
from pathlib import Path
from statistics import median
from typing import TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    from benchmark.run import Observation, RankedHit


MODES = ("keyword", "semantic", "structural", "hybrid")
TOP_K = 5


class Answer(TypedDict):
    id: str
    path: str
    symbol: str
    start_line: int
    end_line: int


class Run(TypedDict):
    commit: str
    parser_version: str
    embedding_model: str
    embedding_version: str
    top_k: int
    questions: list[Answer]
    results: list["Observation"]


@dataclass(frozen=True)
class Metrics:
    recall: float
    reciprocal_rank: float
    line_accuracy: float
    chunk_coverage: float
    median_ms: float
    p95_ms: float


def _covers_answer(matches: list["RankedHit"], answer: Answer) -> bool:
    next_line = answer["start_line"]
    for hit in sorted(matches, key=lambda item: item["start_line"]):
        if hit["start_line"] > next_line:
            break
        next_line = max(next_line, hit["end_line"] + 1)
        if next_line > answer["end_line"]:
            return True
    return False


def score(run: Run) -> dict[str, Metrics]:
    answers = {answer["id"]: answer for answer in run["questions"]}
    count = len(answers)
    if run["top_k"] != TOP_K or not count or count != len(run["questions"]):
        raise ValueError("Expected a nonempty top-five run with unique question IDs")
    observations = {(row["mode"], row["question_id"]): row for row in run["results"]}
    expected = {(mode, qid) for mode in MODES for qid in answers}
    if observations.keys() != expected or len(observations) != len(run["results"]):
        raise ValueError("Expected one observation for each question and search mode")

    metrics: dict[str, Metrics] = {}
    for mode in MODES:
        hits = 0
        reciprocal_sum = 0.0
        exact_lines = 0
        covered = 0
        timings: list[float] = []
        for qid, answer in answers.items():
            row = observations[mode, qid]
            timings.append(row["latency_ms"])
            ranking = row["hits"]
            if len(ranking) > TOP_K or any(
                hit["rank"] != rank for rank, hit in enumerate(ranking, 1)
            ):
                raise ValueError(f"Invalid ranking for {mode} {qid}")
            matches = [hit for hit in ranking if hit["path"] == answer["path"]
                       and hit["symbol"] == answer["symbol"]]
            if matches:
                match = matches[0]
                hits += 1
                reciprocal_sum += 1 / match["rank"]
                if (match["start_line"], match["end_line"]) == (
                    answer["start_line"], answer["end_line"]
                ):
                    exact_lines += 1
                if _covers_answer(matches, answer):
                    covered += 1
        timings.sort()
        metrics[mode] = Metrics(
            hits / count, reciprocal_sum / count, exact_lines / count, covered / count,
            median(timings), timings[ceil(0.95 * count) - 1],
        )
    return metrics


def render(run: Run) -> str:
    lines = [
        "# Requests retrieval benchmark",
        "",
        f"Commit `{run['commit']}`. {len(run['questions'])} questions. "
        f"Embedding model `{run['embedding_model']}` at `{run['embedding_version']}`.",
        "",
        "| Mode | Recall@5 | MRR@5 | Exact lines@5 | Chunk coverage@5 | Median latency | p95 latency |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for mode, m in score(run).items():
        lines.append(
            f"| {mode} | {m.recall:.1%} | {m.reciprocal_rank:.3f} | {m.line_accuracy:.1%} | "
            f"{m.chunk_coverage:.1%} | {m.median_ms:.1f} ms | {m.p95_ms:.1f} ms |"
        )
    lines.extend([
        "",
        "Recall counts the first five results. A hit must match the expected file and symbol. "
        "MRR averages the reciprocal rank of the first hit, with zero for a miss. "
        "Exact line accuracy requires the first correct symbol hit to match both line bounds. "
        "Chunk coverage counts questions where the top five hits for the correct symbol "
        "together cover every answer line. A missed symbol counts against both measures.",
        "",
        "Latency covers one retrieval per question and mode, including query embedding where "
        "used. It excludes model loading, indexing, and connection setup. Timings describe "
        "this run on one machine. Quality results describe one repo and one answer set.",
    ])
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path, help="JSON output from benchmark.run")
    args = parser.parse_args()
    try:
        run: Run = json.loads(args.results.read_text(encoding="utf-8"))
        print(render(run))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Scoring stopped: {exc}\n")


if __name__ == "__main__":
    main()
