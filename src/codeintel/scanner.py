"""Collect local Python source as bytes for the parser."""

from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from hashlib import sha256
from pathlib import Path
import stat


DEFAULT_MAX_FILE_BYTES = 1024 * 1024
EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        "build",
        "dist",
        ".tox",
        "site-packages",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
    }
)


@dataclass(frozen=True)
class FileRecord:
    path: str
    content: bytes = field(repr=False)
    sha256: str
    line_count: int


@dataclass(frozen=True)
class SkippedPath:
    path: str
    reason: str


@dataclass
class ScanResult:
    files: list[FileRecord] = field(default_factory=list)
    skipped: list[SkippedPath] = field(default_factory=list)


def _read_file(path: Path, relative: str, limit: int) -> FileRecord | SkippedPath:
    if path.stat().st_size > limit:
        return SkippedPath(relative, "too_large")
    with path.open("rb") as source:
        content = source.read(limit + 1)
    if len(content) > limit:
        return SkippedPath(relative, "too_large")
    if b"\x00" in content:
        return SkippedPath(relative, "binary")
    return FileRecord(
        relative, content, sha256(content).hexdigest(), len(content.splitlines())
    )


def _inspect(
    path: Path, root: Path, limit: int, exclude_globs: tuple[str, ...]
) -> Path | FileRecord | SkippedPath:
    """Return a directory to visit, a source record, or the reason for skipping."""
    relative = path.relative_to(root).as_posix()
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        return SkippedPath(relative, "outside_root")
    info = path.lstat()
    # Windows directory junctions are reparse points, even on Python 3.11.
    if stat.S_ISLNK(info.st_mode) or (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        return SkippedPath(relative, "link")
    name = path.name.lower()
    if name == ".env" or name.startswith((".env.", "id_rsa")) or name.endswith(".pem"):
        return SkippedPath(relative, "secret_like")
    if any(fnmatchcase(relative, glob) for glob in exclude_globs):
        return SkippedPath(relative, "excluded")
    if stat.S_ISDIR(info.st_mode):
        if name in EXCLUDED_DIRS:
            return SkippedPath(relative, "excluded_directory")
        return resolved
    if not stat.S_ISREG(info.st_mode) or path.suffix.lower() != ".py":
        return SkippedPath(relative, "unsupported")
    return _read_file(resolved, relative, limit)


def scan_repository(
    root: Path,
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    exclude_globs: tuple[str, ...] = (),
) -> ScanResult:
    """Scan a selected repository root. Globs match repo-relative POSIX paths."""
    if max_file_bytes < 0:
        raise ValueError("max_file_bytes must be non-negative")
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(root)

    result = ScanResult()
    pending = [root]
    while pending:
        directory = pending.pop()
        try:
            entries = list(directory.iterdir())
        except OSError:
            result.skipped.append(
                SkippedPath(directory.relative_to(root).as_posix(), "unreadable")
            )
            continue
        for path in entries:
            try:
                entry = _inspect(path, root, max_file_bytes, exclude_globs)
            except (OSError, RuntimeError):  # resolve() can fail on a link cycle.
                entry = SkippedPath(path.relative_to(root).as_posix(), "unreadable")
            if isinstance(entry, Path):
                pending.append(entry)
            elif isinstance(entry, FileRecord):
                result.files.append(entry)
            else:
                result.skipped.append(entry)
    result.files.sort(key=lambda record: record.path)
    result.skipped.sort(key=lambda skipped: skipped.path)
    return result
