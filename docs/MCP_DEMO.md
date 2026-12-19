# Run the repository tools

Steps 5–8 add import and call resolution, an MCP stdio server, local code embeddings, and hybrid retrieval.

Install the project's pinned dependencies using the Python 3.11 virtual environment.

```powershell
.\.venv\Scripts\python -m pip install -e ".[dev]"
docker compose up -d --wait
$env:PGHOST = '127.0.0.1'
$env:PGPORT = '15432'
$env:PGUSER = 'codeintel'
$env:PGDATABASE = 'codeintel'
$env:PGPASSWORD = ((Get-Content -LiteralPath .env | Where-Object { $_.StartsWith('POSTGRES_PASSWORD=') }) -replace '^POSTGRES_PASSWORD=', '')
.\.venv\Scripts\python -m codeintel.cli tests/fixtures/sample_repo --embed
.\.venv\Scripts\python tests/mcp_smoke.py tests/fixtures/sample_repo quote shop/checkout.py
```

The indexing command registers the repository, parses and writes files, embeds chunks when requested, and resolves references. PostgreSQL and the embedding provider must be available. Each file is committed atomically. This command currently scans all files; deletion tracking and incremental reindexing belong to Step 9.

The embedding model is BAAI/bge-small-en-v1.5. The quantized ONNX artifact is pinned to Qdrant/bge-small-en-v1.5-onnx-Q revision aa8f8b060edb00e03bfdd08813a2949946c8ba55. Its 384-dimensional vectors run locally after the initial download. The fixture produced six new chunks on the first run and zero new embeddings on the second run.

Launch the MCP server with `python -m codeintel.server ABSOLUTE_REPOSITORY_PATH`, using the virtual environment's Python and the same PG environment settings. A host can spawn this command as a stdio MCP server. It exposes `find_symbol`, `read_file`, `get_file_dependencies`, `search_code`, and `find_references`. Each result carries a source location. File reads reject paths outside the root and changed files whose hashes differ from the index.

## Search and references

`search_code(query, mode="hybrid", limit=10, path_prefix="")` returns `results`, `modes_used`, and `warnings`. Each result includes a rank, symbol name, path, start/end lines, a bounded excerpt, and matching retrieval methods.

- `keyword` uses PostgreSQL full-text search with the `simple` configuration and trigram matching for symbol-name typos.
- `semantic` embeds the query with the indexed model revision and compares cosine distance in pgvector.
- `structural` recognizes short or qualified symbol names in the query and returns their definitions.
- `hybrid` combines ranks with RRF, using `k=60`. Named structural definitions receive priority before RRF ordering. Overlapping source ranges are removed.

Search returns at most 20 results. Queries are limited to 512 characters, excerpts to 40 lines and 2,000 characters each. `path_prefix` selects a repository-relative file or directory, so `shop/` includes its descendants and `shop/pricing.py` selects that file. A query result is an indexed excerpt and can reflect an earlier file revision.

When vectors or the model are unavailable, hybrid mode returns keyword/structural results and an explicit warning. Semantic-only mode reports an error. Model-version mismatches are rejected. The first semantic call loads the model; later calls in the same server process reuse it.

`find_references(symbol, limit=20)` returns at most 50 call sites linked to a unique definition, with caller names and resolution labels. Use a qualified name when several symbols share a name. `name_match` identifies an uncertain candidate. Unresolved calls have no target definition and are therefore absent from incoming references.

Exercise all modes against the embedded checkout fixture with the actual SDK client.

```powershell
.\.venv\Scripts\python tests/mcp_smoke.py tests/fixtures/sample_repo calculate_total shop/checkout.py --semantic-query "multiply unit price by quantity"
```

## Verification

The SDK client in `tests/mcp_smoke.py` launches the actual server process, initializes MCP, lists tools, and invokes all five through stdio. It also checks invalid paths and arguments. The optional semantic query additionally exercises all four search modes against real embeddings.

For the Step 8 fixture check, keyword, structural, semantic, and hybrid modes each ranked `shop.pricing.calculate_total` first. The semantic query was “multiply unit price by quantity.” Incoming references returned the two known callers. This small fixture verifies integration; retrieval quality across realistic questions will be measured in Step 10.

FastEmbed's native libraries are imported before the server starts its stdio threads. This avoids a Windows NumPy initialization hang observed during the live semantic check. The model itself is loaded on the first semantic request.

The open-source check uses https://github.com/pypa/sampleproject at commit 621e4974ca25ce531773def586ba3ed8e736b3fc. The observed results were the definition of `add_one` in `src/sample/simple.py` on lines 1–2 and the import from `tests/test_simple.py` on line 7. The repository was read as source, never imported or executed.

`mcp-demo.gif` is an animated replay of response summaries from the original three-tool fixture run. Capture an updated replay by adding `--record docs/mcp-demo.gif` on Windows.

Integration tests use a temporary schema in the configured database and remove that schema afterward. Set `CODEINTEL_TEST_DB=1` along with the PG variables to include them.

```powershell
$env:CODEINTEL_TEST_DB = '1'
.\.venv\Scripts\python -m pytest -q -rs
.\.venv\Scripts\ruff check .
.\.venv\Scripts\mypy src
```

## Current limits

Resolution is syntactic and best effort. A single matching method name is labeled `name_match`; ambiguous methods remain unresolved. Imports inside functions and runtime rebinding need more scope information than the current index stores.

Chunks prefer statement boundaries and retain their parent symbol. A single oversized line is split into bounded fragments on that line. The model accepts at most 512 tokens, so unusually dense chunks can exceed its token window despite the character budget. The repository records the model revision and rejects attempts to mix versions.

The verification used a separate Compose project on port 25432. Use the port published by your own Compose service when connecting.
