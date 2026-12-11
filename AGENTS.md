# AGENTS.md — Codebase Intelligence MCP Server

## What this project is
A read-only MCP server that indexes a local Python repository and exposes code-understanding tools.
Pipeline: scanner -> Tree-sitter parser -> structural extractor + chunker -> PostgreSQL + pgvector -> hybrid retrieval -> MCP tools.
Full design: docs/BLUEPRINT.pdf. If something here conflicts with a request, stop and ask.

## Build order and teaching
- Follow docs/BUILD_STEPS.md. Work only on the current step in its progress table.
- I am building this to learn it. When I ask you to explain or quiz me, follow the "Instructions for Codex" section in docs/BUILD_STEPS.md.

## Environment
- Windows, PowerShell, Python 3.11, virtual env in `.venv`.
- Run tests: `.venv\Scripts\python -m pytest -q`
- Lint and types: `.venv\Scripts\ruff check .` and `.venv\Scripts\mypy src`
- Database: PostgreSQL + pgvector via `docker compose up -d`.

## Folder layout (do not invent new top-level folders)
src/codeintel/{config.py, scanner.py, chunking.py, embeddings.py, server.py, cli.py}
src/codeintel/parsing/{python_parser.py, models.py}
src/codeintel/index/{db.py, writer.py, resolver.py, migrations/}
src/codeintel/retrieval/{keyword.py, semantic.py, structural.py, fusion.py}
tests/ (fixture repo in tests/fixtures/sample_repo/), benchmark/

## Hard rules (never break these)
1. Never import, execute or eval code from the repository being indexed. Parsing is syntactic only.
2. Resolve every path with `Path.resolve()` and require `resolved.is_relative_to(root)`. Reject `..` escapes and absolute paths in tool arguments. Do not follow symlinks outside the root.
3. Every retrieval result and MCP tool result includes a repo-relative `path`, `start_line` and `end_line`.
4. Line numbers are 1-based. Tree-sitter rows are 0-based, so add 1. For decorated functions/classes, start_line is the first decorator line (`decorated_definition`).
5. `read_file` returns at most 400 lines. Every tool clamps its `limit` argument and bounds output size.
6. Skip secret-like files (`.env`, `*.pem`, `id_rsa*`) and never log file contents or credentials.
7. Files with syntax errors are still indexed where possible; record `parse_status` and error count, never crash the run.

## Database rules
- Tables: repositories, files, symbols, imports, symbol_refs, chunks (`references` is a reserved SQL word, so the table is `symbol_refs`).
- Full-text search uses the `'simple'` configuration, never `'english'`.
- Writes are one transaction per file: delete that file's old rows, insert new rows, commit.
- Store parser version and embedding model name/version; never mix vectors from different models.
- Use parameterised queries only. No string-formatted SQL.

## Retrieval and references
- Hybrid search fuses keyword, semantic and structural lists with Reciprocal Rank Fusion (k = 60). Return a rank, never call a score "confidence".
- Every reference carries `resolution`: exact | import_resolved | name_match | unresolved.

## How to work
- Work on one module per task. Do not edit files outside the module and its tests unless asked.
- Write or update tests with every change. Before finishing, run pytest, ruff and mypy and fix failures.
- Type hints on all functions. Small, readable functions; no clever one-liners.
- Do not add dependencies without asking first.
- Do not build features outside version 1 scope (call hierarchy, Git URLs, other languages) unless asked.
- End every task with a short summary: what changed, why, and any design decision I should review.
