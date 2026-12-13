"""Build bounded source excerpts with their original symbol and line ranges."""

from collections.abc import Iterator
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import re
from tokenize import detect_encoding

from tree_sitter import Parser

from codeintel.parsing.models import Symbol
from codeintel.parsing.python_parser import LANGUAGE
from codeintel.scanner import FileRecord


@dataclass(frozen=True)
class Chunk:
    symbol: Symbol
    start_line: int
    end_line: int
    content: str
    search_text: str
    digest: str


def _blocks(
    lines: list[str], start: int, end: int, boundaries: set[int], budget: int
) -> Iterator[tuple[int, int, str]]:
    line = start
    while line <= end:
        if len(lines[line - 1]) > budget:
            for pos in range(0, len(lines[line - 1]), budget):
                yield line, line, lines[line - 1][pos : pos + budget]
            line += 1
            continue
        stop = line
        size = 0
        boundary = line
        while stop <= end and size + len(lines[stop - 1]) <= budget:
            if stop in boundaries:
                boundary = stop
            size += len(lines[stop - 1]) + 1
            stop += 1
        if stop <= end and boundary > line:
            stop = boundary
        yield line, stop - 1, "\n".join(lines[line - 1 : stop - 1])
        line = stop


def make_chunks(
    file: FileRecord, symbols: list[Symbol], budget: int = 1200
) -> Iterator[Chunk]:
    if budget < 1:
        raise ValueError("Chunk budget must be positive")
    try:
        encoding, _ = detect_encoding(BytesIO(file.content).readline)
        text = file.content.decode(encoding)
    except (SyntaxError, LookupError, UnicodeError):
        text = file.content.decode("utf-8", "replace")
    lines = text.split("\n")
    tree = Parser(LANGUAGE).parse(text.encode("utf-8"))
    pending = [tree.root_node]
    boundaries: set[int] = set()
    while pending:
        node = pending.pop()
        if node.type == "block":
            boundaries.update(
                child.start_point.row + 1 for child in node.named_children
            )
        pending.extend(node.named_children)
    for symbol in symbols:
        header = f"file: {file.path} | symbol: {symbol.qualified_name} | {symbol.signature[:240]}"
        for start, end, body in _blocks(
            lines, symbol.start_line, symbol.end_line, boundaries, budget
        ):
            content = header + "\n" + body
            words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|_+", " ", content)
            yield Chunk(
                symbol, start, end, content, words, sha256(content.encode()).hexdigest()
            )
