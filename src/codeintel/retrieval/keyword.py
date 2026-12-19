"""PostgreSQL full-text and symbol-name retrieval."""

from psycopg import Connection
from psycopg.rows import TupleRow

from codeintel.retrieval import SearchHit, query_parameters


def search_keyword(
    conn: Connection[TupleRow],
    repo: int,
    query: str,
    limit: int = 20,
    path_prefix: str = "",
) -> list[SearchHit]:
    params = query_parameters(query, limit, path_prefix)
    params["repo"] = repo
    rows = conn.execute(
        """WITH candidates AS (
           SELECT f.rel_path,c.start_line,c.end_line,s.qualified_name,
                  left(c.content,2000) AS snippet,
                  ts_rank_cd(c.search_tsv,plainto_tsquery('simple',%(words)s))
                  + similarity(s.name,%(query)s) AS score
           FROM chunks c JOIN files f ON f.id=c.file_id
           JOIN symbols s ON s.id=c.symbol_id
           WHERE f.repo_id=%(repo)s
             AND (%(prefix)s='' OR f.rel_path=%(prefix)s
                  OR starts_with(f.rel_path,%(prefix)s || '/'))
             AND (c.search_tsv @@ plainto_tsquery('simple',%(words)s)
                  OR s.name %% %(query)s OR s.qualified_name=%(query)s)
           UNION ALL
           SELECT f.rel_path,s.start_line,s.end_line,s.qualified_name,
                  left(coalesce(s.signature,''),2000),
                  similarity(s.name,%(query)s)
           FROM symbols s JOIN files f ON f.id=s.file_id
           WHERE f.repo_id=%(repo)s
             AND (%(prefix)s='' OR f.rel_path=%(prefix)s
                  OR starts_with(f.rel_path,%(prefix)s || '/'))
             AND NOT EXISTS (SELECT 1 FROM chunks c WHERE c.symbol_id=s.id)
             AND (s.name %% %(query)s OR s.qualified_name=%(query)s))
           SELECT rel_path,start_line,end_line,qualified_name,snippet FROM candidates
           ORDER BY score DESC,rel_path,start_line,end_line,qualified_name LIMIT %(limit)s""",
        params,
    ).fetchall()
    return [
        SearchHit(p, a, b, name, snippet, ("keyword",))
        for p, a, b, name, snippet in rows
    ]
