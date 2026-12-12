from pathlib import Path

from codeintel.parsing.models import CallSite, Import
from codeintel.parsing.python_parser import parse_python
from codeintel.scanner import FileRecord, scan_repository


FIXTURE = Path(__file__).resolve().parent / "fixtures" / "sample_repo"


def test_fixture_matches_answer_key() -> None:
    parsed = {f.path: parse_python(f) for f in scan_repository(FIXTURE).files}
    symbols = {
        (s.path, s.qualified_name, s.start_line, s.end_line)
        for result in parsed.values()
        for s in result.symbols
    }
    assert symbols == {
        ("shop/pricing.py", "shop.pricing.calculate_total", 1, 2),
        ("shop/checkout.py", "shop.checkout.Checkout", 4, 7),
        ("shop/checkout.py", "shop.checkout.Checkout.quote", 5, 7),
        ("shop/receipt.py", "shop.receipt.receipt_total", 6, 7),
        ("shop/receipt.py", "shop.receipt.preview", 10, 11),
        ("shop/broken.py", "shop.broken.default_quantity", 1, 2),
    }
    assert [i for result in parsed.values() for i in result.imports] == [
        Import("shop/checkout.py", 1, 1, "pricing", "calculate_total", None, 1),
        Import("shop/receipt.py", 1, 1, "typing", "Any", None, 0),
        Import("shop/receipt.py", 3, 3, "shop.pricing", None, "pricing", 0),
    ]
    assert [c for result in parsed.values() for c in result.calls] == [
        CallSite(
            "shop/checkout.py", 7, 7, "calculate_total", "shop.checkout.Checkout.quote"
        ),
        CallSite(
            "shop/receipt.py",
            7,
            7,
            "pricing.calculate_total",
            "shop.receipt.receipt_total",
        ),
        CallSite("shop/receipt.py", 11, 11, "checkout.quote", "shop.receipt.preview"),
    ]
    for path, result in parsed.items():
        if path == "shop/broken.py":
            assert result.parse_status == "partial"
            assert result.error_count == 1
        else:
            assert result.parse_status == "ok"
            assert result.error_count == 0


def test_async_nested_scopes_and_definition_metadata() -> None:
    content = b'''class Service:
    @register()
    @staticmethod
    async def run(value=default()):
        """Run the job."""
        def nested():
            return work(value)
        return nested()
'''
    result = parse_python(FileRecord("pkg/__init__.py", content, "", 8))
    owner, method, nested = result.symbols
    assert owner.qualified_name == "pkg.Service"
    assert method.kind == "method" and method.is_async
    assert (method.start_line, method.end_line) == (2, 8)
    assert method.decorators == ("@register()", "@staticmethod")
    assert method.docstring == "Run the job."
    assert method.signature == "async def run(value=default()):"
    assert nested.kind == "function"
    assert nested.parent == method.qualified_name
    assert [(c.called_name, c.caller) for c in result.calls] == [
        ("register", owner.qualified_name),
        ("default", owner.qualified_name),
        ("work", nested.qualified_name),
        ("nested", method.qualified_name),
    ]


def test_import_lists_relative_levels_and_wildcard() -> None:
    content = b"from __future__ import annotations\nfrom .. import (a as b, c)\nfrom .tools import *\n"
    result = parse_python(FileRecord("pkg/mod.py", content, "", 3))
    assert [(i.module, i.name, i.alias, i.relative_level) for i in result.imports] == [
        ("__future__", "annotations", None, 0),
        ("", "a", "b", 2),
        ("", "c", None, 2),
        ("tools", "*", None, 1),
    ]


def test_declared_encoding() -> None:
    content = b"# coding: latin-1\r\ndef caf\xe9(): pass\r\n"
    result = parse_python(FileRecord("menu.py", content, "", 2))
    assert result.parse_status == "ok"
    assert result.symbols[0].qualified_name == "menu.caf\u00e9"
    assert result.symbols[0].start_line == 2
