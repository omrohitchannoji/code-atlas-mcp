"""Model-compatible vector retrieval using cosine distance."""

import math

from psycopg import Connection
from psycopg.rows import TupleRow

from codeintel.embeddings import Provider
from codeintel.retrieval import SearchHit, query_parameters


class SemanticUnavailable(ValueError):
    """No usable model or vectors are available for this search."""


def search_semantic(
    conn: Connection[TupleRow],
    repo: int,
    query: str,
    provider: Provider,
    limit: int = 20,
    path_prefix: str = "",
) -> list[SearchHit]:
    params = query_parameters(query, limit, path_prefix)
    row = conn.execute(
        "SELECT embedding_model,embedding_version FROM repositories WHERE id=%s",
        (repo,),
    ).fetchone()
    if row is None or row == (None, None):
        raise SemanticUnavailable("Repository has no embedding model")
    if row != (provider.name, provider.version):
        raise ValueError("Query model differs from the indexed embedding model")
    params.update(repo=repo, model=provider.name, version=provider.version)
    available = conn.execute(
        """SELECT 1 FROM chunks c JOIN files f ON f.id=c.file_id
           WHERE f.repo_id=%(repo)s AND c.embedding_model=%(model)s
             AND c.embedding_version=%(version)s AND c.embedding IS NOT NULL LIMIT 1""",
        params,
    ).fetchone()
    if not available:
        raise SemanticUnavailable("Repository has no compatible vectors")
    try:
        vectors = provider.embed([params["query"]])
    except Exception:
        raise SemanticUnavailable("Query embedding provider unavailable") from None
    if len(vectors) != 1 or len(vectors[0]) != 384:
        raise ValueError("Expected one 384-dimensional query vector")
    vector = vectors[0]
    if not all(math.isfinite(v) for v in vector) or not any(vector):
        raise ValueError("Query vector must be finite and nonzero")
    params["vector"] = str([float(v) for v in vector])
    rows = conn.execute(
        """SELECT f.rel_path,c.start_line,c.end_line,s.qualified_name,left(c.content,2000)
           FROM chunks c JOIN files f ON f.id=c.file_id JOIN symbols s ON s.id=c.symbol_id
           WHERE f.repo_id=%(repo)s AND c.embedding_model=%(model)s
             AND c.embedding_version=%(version)s AND c.embedding IS NOT NULL
             AND vector_norm(c.embedding)>0
             AND (%(prefix)s='' OR f.rel_path=%(prefix)s
                  OR starts_with(f.rel_path,%(prefix)s || '/'))
           ORDER BY c.embedding <=> %(vector)s::vector,f.rel_path,c.start_line,c.end_line,c.id
           LIMIT %(limit)s""",
        params,
    ).fetchall()
    return [
        SearchHit(p, a, b, name, snippet, ("semantic",))
        for p, a, b, name, snippet in rows
    ]
