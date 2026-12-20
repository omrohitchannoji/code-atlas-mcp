"""Named definitions and resolved reference locations."""

import re
from typing import Any

from psycopg import Connection
from psycopg.rows import TupleRow

from codeintel.retrieval import SearchHit, query_parameters


def search_structural(
    conn: Connection[TupleRow],
    repo: int,
    query: str,
    limit: int = 20,
    path_prefix: str = "",
) -> list[SearchHit]:
    params = query_parameters(query, limit, path_prefix)
    identifier = r"[^\W\d]\w*(?:\.[^\W\d]\w*)*"
    names = re.findall(identifier, params["query"])
    explicit_names = re.findall(rf"`({identifier})`", params["query"])
    if re.fullmatch(identifier, params["query"]):
        explicit_names.append(params["query"])
    params.update(repo=repo, names=names, explicit_names=explicit_names,
                  dotted=[name for name in names if "." in name])
    rows = conn.execute(
        """SELECT f.rel_path,s.start_line,s.end_line,s.qualified_name,
                  left(coalesce(c.content,s.signature,''),2000),m.explicit_symbol
           FROM symbols s JOIN files f ON f.id=s.file_id
           CROSS JOIN LATERAL (SELECT s.name=ANY(%(explicit_names)s)
                 OR EXISTS (SELECT 1 FROM unnest(%(dotted)s::text[]) AS d(name)
                            WHERE s.qualified_name=d.name
                               OR right(s.qualified_name,length(d.name)+1)='.' || d.name)
                 AS explicit_symbol) m
           LEFT JOIN LATERAL (SELECT content FROM chunks WHERE symbol_id=s.id
                             ORDER BY start_line,end_line,id LIMIT 1) c ON true
           WHERE f.repo_id=%(repo)s AND (s.name=ANY(%(names)s) OR m.explicit_symbol)
             AND (%(prefix)s='' OR f.rel_path=%(prefix)s
                  OR starts_with(f.rel_path,%(prefix)s || '/'))
           ORDER BY (s.qualified_name=%(query)s) DESC,
                    m.explicit_symbol DESC,(s.name=%(query)s) DESC,
                    f.rel_path,s.start_line,s.id LIMIT %(limit)s""",
        params,
    ).fetchall()
    return [
        SearchHit(p, a, b, name, snippet, ("structural",), explicit_symbol=explicit)
        for p, a, b, name, snippet, explicit in rows
    ]


def find_references(
    conn: Connection[TupleRow], repo: int, symbol: str, limit: int = 20
) -> list[dict[str, Any]]:
    params = query_parameters(symbol, limit)
    params["repo"] = repo
    matches = conn.execute(
        """SELECT s.id FROM symbols s JOIN files f ON f.id=s.file_id
           WHERE f.repo_id=%(repo)s AND s.qualified_name=%(query)s LIMIT 2""",
        params,
    ).fetchall()
    if not matches:
        matches = conn.execute(
            """SELECT s.id FROM symbols s JOIN files f ON f.id=s.file_id
               WHERE f.repo_id=%(repo)s AND s.name=%(query)s LIMIT 2""",
            params,
        ).fetchall()
    if len(matches) > 1:
        raise ValueError("Ambiguous symbol; use a unique qualified name")
    if not matches:
        return []
    params["target"] = matches[0][0]
    rows = conn.execute(
        """SELECT f.rel_path,r.start_line,r.end_line,left(s.qualified_name,1024),
                  left(r.target_name,512),r.resolution,r.ref_kind
           FROM symbol_refs r JOIN files f ON f.id=r.file_id
           LEFT JOIN symbols s ON s.id=r.caller_symbol_id
           WHERE f.repo_id=%(repo)s AND r.target_symbol_id=%(target)s
           ORDER BY f.rel_path,r.start_line,r.end_line,r.id LIMIT %(limit)s""",
        params,
    ).fetchall()
    return [
        dict(
            path=p,
            start_line=a,
            end_line=b,
            caller=caller,
            target_name=name,
            resolution=resolution,
            kind=kind,
            rank=i,
        )
        for i, (p, a, b, caller, name, resolution, kind) in enumerate(rows, 1)
    ]
