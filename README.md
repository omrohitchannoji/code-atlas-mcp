# Code Atlas MCP

Code Atlas is a read-only Model Context Protocol (MCP) server for local Python repositories. An MCP client can ask it where a symbol is defined, what calls it, or which code is relevant to a question. Results point to repository-relative paths and line numbers you can inspect. Code Atlas parses source files without importing or executing them.

[Watch the two-minute demo](docs/code-atlas-demo.mp4) ([captions](docs/code-atlas-demo.vtt)) to see it find `calculate_total`, trace its callers, and update the index after an edit.

## Architecture

```mermaid
flowchart TD
    A[Local Python repository] --> B[CLI scanner and file hashes]
    B --> C[Tree-sitter parser]
    C --> D[Symbols, imports, and call sites]
    C --> E[Code chunks and local BGE embeddings]
    D --> F[(PostgreSQL and pgvector)]
    E --> F
    F --> G[Resolve imports and call targets]
    G --> F
    F --> H[Keyword, semantic, and structural retrieval]
    H --> I[Hybrid ranking with reciprocal rank fusion]
    F --> J[Read-only MCP tools]
    I --> J
    J <-->|stdio| K[MCP client]
```

The CLI builds the index. PostgreSQL stores the code structure and pgvector stores embeddings when you index with `--embed`. The MCP server reads that index to answer tool calls. Run `reindex` after editing source so it can skip unchanged files and refresh affected references.

## Try it on Windows

You need Git, Python **3.11** with the Windows `py` launcher, and Docker Desktop running with Compose. The first setup downloads Python dependencies and the embedding model. The model runs locally and requires no API key.

### 1. Clone and install

```powershell
git clone https://github.com/omrohitchannoji/code-atlas-mcp.git
Set-Location code-atlas-mcp
py -3.11 -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
```

### 2. Configure and start PostgreSQL

Run this in the repository root. It creates a local, ignored `.env` with a generated password on the first run and reuses it on later runs. If port `15432` is already in use, change `$composePort` below before the first run. If `.env` already exists, change `CODEINTEL_DB_PORT` there instead.

```powershell
$composePort = '15432'
if (-not (Test-Path -LiteralPath .env)) {
    $dbPassword = [guid]::NewGuid().ToString('N')
    @("POSTGRES_PASSWORD=$dbPassword", "CODEINTEL_DB_PORT=$composePort") |
        Set-Content -LiteralPath .env -Encoding ascii
}

$dbSettings = ConvertFrom-StringData -StringData (Get-Content -LiteralPath .env -Raw)
$env:POSTGRES_PASSWORD = $dbSettings.POSTGRES_PASSWORD
$env:CODEINTEL_DB_PORT = $dbSettings.CODEINTEL_DB_PORT
docker compose up -d --wait

$env:PGHOST = '127.0.0.1'
$env:PGPORT = $env:CODEINTEL_DB_PORT
if (-not $env:PGPORT) { $env:PGPORT = '15432' }
$env:PGUSER = 'codeintel'
$env:PGDATABASE = 'codeintel'
$env:PGPASSWORD = $env:POSTGRES_PASSWORD
```

Keep using this PowerShell session for the next commands so they inherit the connection settings. Compose starts the database. The Python commands build the index and run the MCP server. If you reuse a database volume, keep its original password. Changing `.env` alone will not change the password in an initialized database.

### 3. Index the sample and call the tools

```powershell
.\.venv\Scripts\python -m codeintel.cli tests/fixtures/sample_repo --embed
.\.venv\Scripts\python tests/mcp_smoke.py tests/fixtures/sample_repo calculate_total shop/checkout.py --semantic-query "multiply unit price by quantity"
```

On a fresh database, indexing reports **5 files and 6 new chunks**. The smoke client launches the actual server over stdio and exercises all five tools. It should find `calculate_total` in `shop/pricing.py` at lines 1–2 and report two call sites. The Windows symlink warning during the first model download can appear even when indexing succeeds.

To index another local Python repository, pass its path to `codeintel.cli` in place of `tests/fixtures/sample_repo`. After editing it, run `reindex` with that same path. An unchanged run against the sample skips all five files.

```powershell
.\.venv\Scripts\python -m codeintel.cli reindex tests/fixtures/sample_repo
```

### 4. Connect your MCP client

Configure your client to launch a **stdio** server with the absolute path to `.venv\Scripts\python.exe` as its command. Set its arguments to `-m`, `codeintel.server`, and the absolute path to the indexed repository. Provide the same `PGHOST`, `PGPORT`, `PGUSER`, `PGDATABASE`, and `PGPASSWORD` values through your client's environment settings. The server accesses the database directly and serves one selected repository per process.

| MCP tool | Example arguments | What to expect on the sample |
| --- | --- | --- |
| `find_symbol` | `{"name":"calculate_total"}` | Definition in `shop/pricing.py`, lines 1–2. |
| `read_file` | `{"path":"shop/pricing.py","start_line":1,"end_line":2}` | Two numbered lines from the indexed file. |
| `get_file_dependencies` | `{"path":"shop/checkout.py","direction":"imports"}` | The import on line 1 points to `shop/pricing.py`. |
| `search_code` | `{"query":"multiply unit price by quantity","mode":"semantic","limit":5}` | Ranked source locations for the query. |
| `find_references` | `{"symbol":"shop.pricing.calculate_total"}` | Two caller locations with resolution labels. |

Once you're finished, `docker compose down` stops and removes the Compose containers while keeping the index volume.

## Benchmark

The benchmark uses 30 questions on a pinned version of Requests with the local BGE Small model. Recall@5 is the share of questions whose expected file and symbol appear in the first five results. MRR@5 also accounts for how high the first correct result ranks. Exact lines@5 measures whether the first correct result matches both line boundaries. Chunk coverage@5 allows several returned chunks for that symbol to cover the answer together.

| Search mode | Recall@5 before | Recall@5 after | MRR@5 after | Exact lines@5 after | Chunk coverage@5 after | Median latency after |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Keyword | 3.3% | 3.3% | 0.033 | 0.0% | 3.3% | 35.1 ms |
| Semantic | 66.7% | 66.7% | 0.466 | 23.3% | 46.7% | 26.0 ms |
| Structural | 0.0% | 16.7% | 0.167 | 16.7% | 16.7% | 8.5 ms |
| Hybrid | 50.0% | 60.0% | 0.390 | 33.3% | 50.0% | 78.0 ms |

Restricting structural priority to explicit symbol matches and recognizing dotted names such as `Session.prepare_request` improved hybrid from 15 to 18 top-five hits. Semantic still led with 20. The same questions informed the change and measured it, so these results describe this development set. Timings are from one local run per configuration. The [benchmark report](benchmark/README.md) includes the method, raw results, and reproduction commands.

## Limitations

- Indexing supports Python source. Call and import resolution is syntactic and can miss dynamic dispatch, runtime rebinding, or imports the index cannot resolve. A `name_match` reference is a candidate.
- Search works from the index. Run `reindex` after edits for fresh results. `read_file` rejects content that differs from the indexed hash.
- Keyword search struggles with full-sentence questions on the benchmark. Structural search works best when you name a symbol. Exact line ranges can miss a useful result when a function spans multiple chunks.
