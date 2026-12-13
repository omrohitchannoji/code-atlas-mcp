"""Resolve syntactic references after all files have been written."""

from collections import defaultdict
from pathlib import PurePosixPath

from psycopg import Connection
from psycopg.rows import TupleRow


def _module(source: str, path: str, module: str, level: int) -> str | None:
    if not level:
        return module
    parts = source.split(".")
    if PurePosixPath(path).name != "__init__.py":
        parts.pop()
    if level > len(parts):
        return None
    return ".".join([*parts[: len(parts) - level + 1], *([module] if module else [])])


def resolve_repository(conn: Connection[TupleRow], repo_id: int) -> None:
    """Refresh import destinations and caller-to-target edges for one repository."""
    with conn.transaction():
        if not conn.execute(
            "SELECT id FROM repositories WHERE id=%s FOR UPDATE", (repo_id,)
        ).fetchone():
            raise ValueError("Unknown repository")
        files = conn.execute(
            "SELECT id,module_name,rel_path FROM files WHERE repo_id=%s", (repo_id,)
        ).fetchall()
        modules = {module: fid for fid, module, _ in files}
        for fid, module, path in files:
            if path.startswith("src/") and module.startswith("src."):
                modules.setdefault(module.removeprefix("src."), fid)
        names = {fid: (module, path) for fid, module, path in files}
        symbols: dict[str, list[int]] = defaultdict(list)
        methods: dict[str, list[int]] = defaultdict(list)
        scopes: dict[int, tuple[str, int | None, str]] = {}
        for sid, qualified, name, parent, kind in conn.execute(
            """SELECT s.id,s.qualified_name,s.name,s.parent_id,s.kind FROM symbols s
               JOIN files f ON s.file_id=f.id WHERE f.repo_id=%s""",
            (repo_id,),
        ):
            symbols[qualified].append(sid)
            if qualified.startswith("src."):
                symbols[qualified.removeprefix("src.")].append(sid)
            scopes[sid] = (qualified, parent, kind)
            if kind == "method":
                methods[name].append(sid)

        bindings: dict[tuple[int, str], set[str | None]] = defaultdict(set)
        for iid, fid, raw, imported, alias, level in conn.execute(
            """SELECT i.id,file_id,module,imported_name,alias,relative_level FROM imports i
               JOIN files f ON f.id=i.file_id WHERE f.repo_id=%s""",
            (repo_id,),
        ).fetchall():
            base = _module(*names[fid], raw, level)
            target = (
                ".".join(filter(None, (base, imported))) if base is not None else None
            )
            if imported:
                local = alias or imported
                destination = modules.get(target or "", modules.get(base or ""))
            else:
                local = alias or raw.split(".")[0]
                destination = modules.get(base or "")
                if not alias:
                    target = local
            bindings[fid, local].add(target if destination is not None else None)
            conn.execute(
                "UPDATE imports SET resolved_file_id=%s WHERE id=%s", (destination, iid)
            )

        for rid, fid, caller, called in conn.execute(
            """SELECT r.id,file_id,caller_symbol_id,target_name FROM symbol_refs r
               JOIN files f ON f.id=r.file_id WHERE f.repo_id=%s""",
            (repo_id,),
        ).fetchall():
            ids: list[int] = []
            resolution = "unresolved"
            parts = called.split(".")
            if all(part.isidentifier() for part in parts):
                scope = caller
                prefixes: list[str] = []
                while scope is not None:
                    prefix, scope, kind = scopes[scope]
                    if kind != "class" or not prefixes:
                        prefixes.append(prefix)
                prefixes.append(names[fid][0])
                for prefix in prefixes:
                    ids = symbols.get(f"{prefix}.{called}", [])
                    if ids:
                        resolution = "exact"
                        break
                binding = bindings.get((fid, parts[0]))
                if not ids and binding:
                    if len(binding) == 1 and None not in binding:
                        full = ".".join([str(next(iter(binding))), *parts[1:]])
                        ids = symbols.get(full, [])
                        resolution = "import_resolved"
                elif not ids and len(parts) > 1:
                    ids = methods.get(parts[-1], [])
                    resolution = "name_match"
            unique = len(ids) == 1
            conn.execute(
                "UPDATE symbol_refs SET target_symbol_id=%s,resolution=%s WHERE id=%s",
                (
                    ids[0] if unique else None,
                    resolution if unique else "unresolved",
                    rid,
                ),
            )
