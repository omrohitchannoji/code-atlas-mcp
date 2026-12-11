from pathlib import Path


FIXTURES = (Path(__file__).resolve().parent / "fixtures").resolve()
SAMPLE = (FIXTURES / "sample_repo").resolve()


def test_answer_key_points_to_source_lines() -> None:
    """Check the hand-written line references without running fixture code."""
    answer_key = (FIXTURES / "EXPECTED.md").read_text(encoding="utf-8")
    rows = [line for line in answer_key.splitlines() if line.startswith("| `")]
    assert rows, "Expected source locations in the answer key"
    for row in rows:
        cells = [cell.strip().strip("`") for cell in row.strip("|").split("|")]
        relative_path, span = cells[0].split(":")
        path = (SAMPLE / relative_path).resolve()
        assert path.is_relative_to(SAMPLE)
        lines = path.read_text(encoding="utf-8").splitlines()
        start, separator, end = span.partition("-")
        first = int(start)
        last = int(end) if separator else first
        assert 1 <= first <= last <= len(lines), cells[0]
        assert lines[first - 1].strip() == cells[1], cells[0]
        if separator:
            assert lines[last - 1].strip() == cells[2], cells[0]


def test_fixture_edge_cases_are_present() -> None:
    assert (SAMPLE / "shop" / "__init__.py").stat().st_size == 0
    assert (SAMPLE / ".env").is_file()
    assert (SAMPLE / "venv" / "ignored.py").is_file()
    broken = (SAMPLE / "shop" / "broken.py").read_text(encoding="utf-8")
    assert broken.splitlines()[4] == ")"
