"""Exercise the live server over stdio. See docs/MCP_DEMO.md for usage."""

import argparse
import asyncio
import os
from pathlib import Path
import sys
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def exercise(root: Path, symbol: str, path: str) -> list[str]:
    env = {k: v for k, v in os.environ.items() if k.startswith("PG")}
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "codeintel.server", str(root.resolve(strict=True))],
        env=env,
    )
    log = []
    async with (
        stdio_client(params) as (reader, writer),
        ClientSession(reader, writer) as client,
    ):
        await client.initialize()
        names = sorted(t.name for t in (await client.list_tools()).tools)
        assert names == ["find_symbol", "get_file_dependencies", "read_file"]
        log.append("Connected via stdio: " + ", ".join(names))

        async def call(name: str, args: dict[str, Any]) -> Any:
            response = await client.call_tool(name, args)
            assert not response.isError, name
            value = response.structuredContent
            assert value is not None
            return value.get("result", value)

        hits = await call("find_symbol", {"name": symbol})
        hit = next(h for h in hits if h["matched_by"] == "exact")
        log.append(
            f"find_symbol({symbol}) -> {hit['path']} lines {hit['start_line']}-{hit['end_line']}"
        )
        read = await call(
            "read_file",
            {
                "path": hit["path"],
                "start_line": hit["start_line"],
                "end_line": hit["end_line"],
            },
        )
        assert read["lines"][0]["number"] == hit["start_line"]
        log.append(f"read_file({hit['path']}) -> {len(read['lines'])} numbered lines")
        deps = await call("get_file_dependencies", {"path": path})
        internal = next(d for d in deps if d["internal"])
        log.append(
            f"get_file_dependencies({path}) -> {internal['target_path']} (line {internal['start_line']})"
        )
        for name, args in [
            ("read_file", {"path": "../outside.py"}),
            ("read_file", {"path": str(root.resolve())}),
            ("read_file", {"path": ".env"}),
            ("find_symbol", {"name": " "}),
        ]:
            assert (await client.call_tool(name, args)).isError
    return log


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("symbol")
    parser.add_argument("path")
    parser.add_argument(
        "--record", type=Path, help="Save an animated replay of verified responses"
    )
    args = parser.parse_args()
    transcript = asyncio.run(exercise(args.root, args.symbol, args.path))
    print("\n".join(transcript))
    if args.record:
        from PIL import Image, ImageDraw, ImageFont

        font = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", 18)
        frames = []
        for count in range(1, len(transcript) + 1):
            frame = Image.new("RGB", (1200, 260), (18, 24, 32))
            draw = ImageDraw.Draw(frame)
            draw.text(
                (24, 20),
                "Code Atlas - replay of verified MCP responses",
                font=font,
                fill="white",
            )
            for index, line in enumerate(transcript[:count]):
                draw.text((24, 65 + index * 38), line, font=font, fill=(125, 220, 170))
            frames.append(frame)
        frames[0].save(
            args.record, save_all=True, append_images=frames[1:], duration=1800, loop=0
        )
