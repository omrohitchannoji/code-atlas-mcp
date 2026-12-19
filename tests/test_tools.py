import asyncio
from hashlib import sha256
import os
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from psycopg import Connection
from psycopg.rows import TupleRow

from codeintel.index.db import register_repository
from codeintel.index.writer import write_file
from codeintel.parsing.python_parser import parse_python
from codeintel.scanner import FileRecord


def test_live_tool_limits_and_stale_files(
    db: Connection[TupleRow], tmp_path: Path
) -> None:
    path = tmp_path / "large.py"
    content = b"# line\n" * 500 + b"def duplicate(): pass\n" * 30
    path.write_bytes(content)
    file = FileRecord("large.py", content, sha256(content).hexdigest(), 530)
    repo = register_repository(db, tmp_path)
    write_file(db, repo, file, parse_python(file))
    schema = db.execute("SELECT current_schema()").fetchone()[0]

    async def check() -> None:
        env = {k: v for k, v in os.environ.items() if k.startswith("PG")}
        env["PGOPTIONS"] = f"-c search_path={schema},public"
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "codeintel.server", str(tmp_path)],
            env=env,
        )
        async with (
            stdio_client(params) as (reader, writer),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            result = await client.call_tool(
                "read_file", {"path": "large.py", "end_line": 10000}
            )
            assert not result.isError
            assert len(result.structuredContent["lines"]) == 400
            assert result.structuredContent["end_line"] == 400
            hits = await client.call_tool(
                "find_symbol", {"name": "duplicate", "limit": 10000}
            )
            assert len(hits.structuredContent["result"]) == 25
            for mode in ("keyword", "structural", "hybrid"):
                search = await client.call_tool(
                    "search_code", {"query": "duplicate", "mode": mode, "limit": 10000}
                )
                assert not search.isError
                assert len(search.structuredContent["results"]) == 20
                assert all(
                    "path" in hit and "start_line" in hit and "end_line" in hit
                    for hit in search.structuredContent["results"]
                )
                if mode == "hybrid":
                    assert search.structuredContent["warnings"]
                    assert search.structuredContent["modes_used"] == [
                        "keyword",
                        "structural",
                    ]
            for args in (
                {"query": ""},
                {"query": "duplicate", "path_prefix": "../outside"},
                {"query": "duplicate", "mode": "invalid"},
                {"query": "duplicate", "mode": "semantic"},
            ):
                assert (await client.call_tool("search_code", args)).isError
            assert (
                await client.call_tool("find_references", {"symbol": "duplicate"})
            ).isError
            for args in (
                {"path": "../secret.py"},
                {"path": "C:/secret.py"},
                {"path": "large.py", "start_line": 0},
                {"path": "large.py", "start_line": 9999},
            ):
                assert (await client.call_tool("read_file", args)).isError
            path.write_bytes(content + b"# changed")
            assert (await client.call_tool("read_file", {"path": "large.py"})).isError

    asyncio.run(check())
