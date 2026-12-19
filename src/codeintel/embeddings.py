"""Versioned local embeddings and atomic per-file indexing."""

from collections.abc import Sequence
import math
from pathlib import Path
from typing import Protocol

# Load native NumPy libraries before MCP starts its Windows stdio threads.
from fastembed import TextEmbedding

from psycopg import Connection
from psycopg.rows import TupleRow

from codeintel.chunking import make_chunks
from codeintel.index.writer import write_file
from codeintel.parsing.models import ParseResult
from codeintel.scanner import FileRecord

MODEL = "BAAI/bge-small-en-v1.5"
REVISION = "aa8f8b060edb00e03bfdd08813a2949946c8ba55"


class Provider(Protocol):
    name: str
    version: str

    def embed(self, texts: list[str]) -> Sequence[Sequence[float]]: ...


class LocalBGE:
    name = MODEL
    version = REVISION

    def __init__(self) -> None:
        from huggingface_hub import snapshot_download
        from huggingface_hub.errors import LocalEntryNotFoundError

        repo = "Qdrant/bge-small-en-v1.5-onnx-Q"
        try:
            path = snapshot_download(repo, revision=REVISION, local_files_only=True)
        except LocalEntryNotFoundError:
            path = snapshot_download(
                repo,
                revision=REVISION,
                allow_patterns=[
                    "*.json",
                    "model_optimized.onnx",
                    "vocab.txt",
                    "special_tokens_map.txt",
                ],
            )
        if not Path(path, "model_optimized.onnx").is_file():
            raise ValueError("Pinned model cache is incomplete")
        self.model = TextEmbedding(
            model_name=MODEL, specific_model_path=path, local_files_only=True, threads=2
        )

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [v.tolist() for v in self.model.embed(texts, batch_size=32)]


def index_with_embeddings(
    conn: Connection[TupleRow],
    repo: int,
    file: FileRecord,
    parsed: ParseResult,
    provider: Provider,
) -> int:
    """Rewrite a file and reattach unchanged vectors. Return newly embedded text count."""
    with conn.transaction():
        row = conn.execute(
            "SELECT embedding_model,embedding_version FROM repositories WHERE id=%s FOR UPDATE",
            (repo,),
        ).fetchone()
        if row is None or row not in [(None, None), (provider.name, provider.version)]:
            raise ValueError(
                "Incompatible embedding model; rebuild the repository index"
            )
        conn.execute(
            "UPDATE repositories SET embedding_model=%s,embedding_version=%s WHERE id=%s",
            (provider.name, provider.version, repo),
        )
        cached = dict(
            conn.execute(
                """SELECT c.content_sha256,c.embedding::text FROM chunks c
            JOIN files f ON f.id=c.file_id WHERE f.repo_id=%s AND f.rel_path=%s
            AND c.embedding_model=%s AND c.embedding_version=%s AND c.embedding IS NOT NULL""",
                (repo, file.path, provider.name, provider.version),
            ).fetchall()
        )
        file_id = write_file(conn, repo, file, parsed)
        ids = {
            (q, a, b): sid
            for sid, q, a, b in conn.execute(
                "SELECT id,qualified_name,start_line,end_line FROM symbols WHERE file_id=%s",
                (file_id,),
            )
        }
        chunks = list(make_chunks(file, parsed.symbols))
        missing = {c.digest: c.content for c in chunks if c.digest not in cached}
        keys = list(missing)
        for offset in range(0, len(keys), 32):
            batch = keys[offset : offset + 32]
            vectors = provider.embed([missing[k] for k in batch])
            for key, vector in zip(batch, vectors, strict=True):
                if len(vector) != 384 or not all(math.isfinite(x) for x in vector):
                    raise ValueError("Invalid embedding")
                cached[key] = str([float(x) for x in vector])
        with conn.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO chunks (file_id,symbol_id,start_line,end_line,
                content,content_sha256,search_text,embedding,embedding_model,embedding_version)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s::vector,%s,%s)""",
                [
                    (
                        file_id,
                        ids[
                            c.symbol.qualified_name,
                            c.symbol.start_line,
                            c.symbol.end_line,
                        ],
                        c.start_line,
                        c.end_line,
                        c.content,
                        c.digest,
                        c.search_text,
                        cached[c.digest],
                        provider.name,
                        provider.version,
                    )
                    for c in chunks
                ],
            )
    return len(missing)
