"""Extract Python syntax facts without opening or importing the indexed file."""

from importlib.metadata import version
from io import BytesIO
from pathlib import PurePosixPath
from tokenize import detect_encoding
from typing import Literal

from tree_sitter import Language, Node, Parser
import tree_sitter_python

from codeintel.parsing.models import CallSite, Import, ParseResult, Symbol
from codeintel.scanner import FileRecord


LANGUAGE = Language(tree_sitter_python.language())
PARSER_VERSION = (
    f"tree-sitter/{version('tree-sitter')} "
    f"tree-sitter-python/{version('tree-sitter-python')} extractor/1"
)


def _text(node: Node) -> str:
    return (node.text or b"").decode("utf-8", errors="replace")


def _lines(node: Node) -> tuple[int, int]:
    start = node.start_point.row + 1
    # End points are exclusive. Column zero belongs to the next line.
    end = node.end_point.row + int(node.end_point.column > 0)
    return start, max(start, end)


def _docstring(body: Node) -> str | None:
    for statement in body.named_children:
        if statement.type == "comment":
            continue
        value = statement.named_child(0) if statement.named_child_count else None
        if (
            statement.type == "expression_statement"
            and value
            and value.type == "string"
        ):
            opening = value.named_child(0)
            if opening and not any(c in _text(opening).lower() for c in ("f", "b")):
                return "".join(
                    _text(n) for n in value.named_children if n.type == "string_content"
                )
        break
    return None


def _symbol(node: Node, parent: Symbol | None, module: str, path: str) -> Symbol | None:
    identifier = node.child_by_field_name("name")
    body = node.child_by_field_name("body")
    if not identifier or identifier.is_missing or not body:
        return None
    name = _text(identifier)
    prefix = parent.qualified_name if parent else module
    wrapper = node.parent
    decorated = wrapper is not None and wrapper.type == "decorated_definition"
    location = wrapper if wrapper is not None and decorated else node
    decorators = tuple(
        _text(n) for n in location.named_children if n.type == "decorator"
    )
    colon = next((n for n in node.children if n.type == ":"), None)
    header_end = colon.end_byte if colon else body.start_byte
    signature = (node.text or b"")[: header_end - node.start_byte].decode(
        "utf-8", "replace"
    )
    kind: Literal["function", "method", "class"] = "function"
    if node.type == "class_definition":
        kind = "class"
    elif parent and parent.kind == "class":
        kind = "method"
    return Symbol(
        path,
        *_lines(location),
        name,
        f"{prefix}.{name}" if prefix else name,
        parent.qualified_name if parent else None,
        kind,
        node.children[0].type == "async",
        signature,
        decorators,
        _docstring(body),
    )


def _imports(node: Node, path: str) -> list[Import]:
    source = node.child_by_field_name("module_name")
    module = _text(source) if source else ""
    from_import = node.type != "import_statement"
    if node.type == "future_import_statement":
        module = "__future__"
    level = len(module) - len(module.lstrip("."))
    names = node.children_by_field_name("name")
    names.extend(n for n in node.named_children if n.type == "wildcard_import")
    records = []
    for item in names:
        target = item.child_by_field_name("name") or item
        alias = item.child_by_field_name("alias")
        records.append(
            Import(
                path,
                *_lines(node),
                module[level:] if from_import else _text(target),
                _text(target) if from_import else None,
                _text(alias) if alias else None,
                level,
            )
        )
    return records


def parse_python(file: FileRecord) -> ParseResult:
    """Parse scanner bytes and retain recoverable facts even after syntax errors."""
    result = ParseResult(file.path, PARSER_VERSION)
    try:
        encoding, _ = detect_encoding(BytesIO(file.content).readline)
        source = file.content.decode(encoding).encode("utf-8")
    except (SyntaxError, UnicodeError, LookupError):
        result.error_count += 1
        source = file.content.decode("utf-8", "replace").encode("utf-8")
    tree = Parser(LANGUAGE).parse(source)
    parts = PurePosixPath(file.path).with_suffix("").parts
    module = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
    pending: list[tuple[Node, Symbol | None]] = [(tree.root_node, None)]
    while pending:
        node, scope = pending.pop()
        if node.is_error or node.is_missing:
            result.error_count += 1
        symbol = None
        if node.type in {"function_definition", "class_definition"}:
            symbol = _symbol(node, scope, module, file.path)
            if symbol:
                result.symbols.append(symbol)
        elif node.type in {
            "import_statement",
            "import_from_statement",
            "future_import_statement",
        }:
            result.imports.extend(_imports(node, file.path))
        elif node.type == "call":
            target = node.child_by_field_name("function")
            if target:
                result.calls.append(
                    CallSite(
                        file.path,
                        *_lines(node),
                        _text(target),
                        scope.qualified_name if scope else None,
                    )
                )
        body = node.child_by_field_name("body") if symbol else None
        for child in reversed(node.children):
            # Defaults, bases and decorators are evaluated in the enclosing scope.
            pending.append((child, symbol if child == body else scope))
    return result
