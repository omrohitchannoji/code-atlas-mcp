from hashlib import sha256
import os
from pathlib import Path

import pytest

from codeintel.scanner import SkippedPath, scan_repository


FIXTURE = Path(__file__).resolve().parent / "fixtures" / "sample_repo"


def test_checkout_fixture() -> None:
    result = scan_repository(FIXTURE)
    assert [record.path for record in result.files] == [
        "shop/__init__.py",
        "shop/broken.py",
        "shop/checkout.py",
        "shop/pricing.py",
        "shop/receipt.py",
    ]
    assert result.files[0].line_count == 0
    assert result.files[1].line_count == 5
    assert result.skipped == [
        SkippedPath(".env", "secret_like"),
        SkippedPath("venv", "excluded_directory"),
    ]


def test_bytes_line_count_and_hash(tmp_path: Path) -> None:
    source = tmp_path / "sample.py"
    content = b"# coding: latin-1\r\n# caf\xe9"
    source.write_bytes(content)
    first = scan_repository(tmp_path).files[0]
    assert first.content == content
    assert first.line_count == 2
    assert first.sha256 == sha256(content).hexdigest()
    assert scan_repository(tmp_path).files[0] == first
    source.write_bytes(content + b"\r\n")
    changed = scan_repository(tmp_path).files[0]
    assert changed.sha256 != first.sha256
    assert changed.line_count == 2


def test_size_boundary_and_skip_reasons(tmp_path: Path) -> None:
    for name in ("fits.py", "big.py", "id_rsa.py", "key.pem", "notes.md", "custom.py"):
        (tmp_path / name).write_bytes(b"x" * (5 if name == "big.py" else 4))
    (tmp_path / "binary.py").write_bytes(b"\x00")
    result = scan_repository(tmp_path, max_file_bytes=4, exclude_globs=("custom*.py",))
    assert [record.path for record in result.files] == ["fits.py"]
    assert {entry.path: entry.reason for entry in result.skipped} == {
        "big.py": "too_large",
        "id_rsa.py": "secret_like",
        "key.pem": "secret_like",
        "notes.md": "unsupported",
        "custom.py": "excluded",
        "binary.py": "binary",
    }


def test_directory_link_cannot_escape_root(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "external.py").write_bytes(b"x = 1")
    link = root / "linked"
    if os.name == "nt":
        # A junction exercises directory redirection without symlink privileges.
        import _winapi

        try:
            _winapi.CreateJunction(str(outside), str(link))
        except PermissionError:
            pytest.skip("Environment disallows creating directory junctions")
    else:
        link.symlink_to(outside, target_is_directory=True)
    result = scan_repository(root)
    assert result.files == []
    assert result.skipped == [SkippedPath("linked", "outside_root")]


def test_external_file_symlink(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    outside = tmp_path / "private.py"
    outside.write_bytes(b"x = 1")
    try:
        (root / "public.py").symlink_to(outside)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("Windows requires symlink permission for this test")
        raise
    result = scan_repository(root)
    assert result.files == []
    assert result.skipped == [SkippedPath("public.py", "outside_root")]


def test_file_resolving_outside_is_rejected_before_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    source = root / "alias.py"
    source.touch()
    real_resolve = Path.resolve

    def resolve(path: Path, strict: bool = False) -> Path:
        if path == source:
            return tmp_path / "elsewhere.py"
        return real_resolve(path, strict=strict)

    monkeypatch.setattr(Path, "resolve", resolve)
    result = scan_repository(root)
    assert result.files == []
    assert result.skipped == [SkippedPath("alias.py", "outside_root")]


def test_invalid_arguments(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        scan_repository(tmp_path / "missing")
    file = tmp_path / "file.py"
    file.touch()
    with pytest.raises(NotADirectoryError):
        scan_repository(file)
    with pytest.raises(ValueError):
        scan_repository(tmp_path, max_file_bytes=-1)
