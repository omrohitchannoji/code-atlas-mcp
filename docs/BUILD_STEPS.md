# BUILD_STEPS.md — Codebase Intelligence MCP Server

This file is the build order for the project and a learning guide for me (Omrohit).
I am building this project to learn it deeply and explain it in interviews, not just to finish it.
Full design reference: `docs/BLUEPRINT.pdf`. Project rules: `AGENTS.md`.

---

## How I work (two sessions a day)

**Morning — build session**
1. Check the progress table below and pick the current step.
2. Ask Codex for a plan only. Read it, correct it, approve it.
3. Codex implements the plan until pytest, ruff and mypy pass.

**Night — understand session (after a ~5 hour break)**
1. Read every changed file myself.
2. Ask Codex to explain the code and quiz me.
3. Run it myself on the fixture repo.
4. Write 5 lines in `docs/devlog.md`: what I built, how it works, one decision I made.
5. Commit. No new steps at night — only understanding and small fixes.

A step is finished only when its checks pass **and** I can answer its "Understand" questions without looking.

---

## Instructions for Codex

- Work only on the **current step** in the progress table. Do not start the next step.
- **Morning prompts:** when I ask for a plan, list the files you will create or change, the functions with one-line purposes, the tests you will write, and any decision I should make. Do not write code until I approve.
- **Night prompts:** when I ask you to explain or quiz me:
  - Explain in plain language first, then walk through the code in reading order, quoting line numbers.
  - Connect each part to the "How it works" text of the step.
  - Ask me the step's "Understand" questions one at a time. Wait for my answer, then tell me what I got right and what I missed. Do not give the answer before I try.
  - Point out one edge case I might be asked about in an interview.
- When I say a step is done, update its row in the progress table (status and date). Do not tick steps yourself.
- If a step needs a decision not covered here or in the blueprint, stop and ask me.

---

## Progress table

| Step | Name | Status | Date done |
|------|------|--------|-----------|
| 0 | Setup | done | 2026-12-11 |
| 1 | Fixture repo | done | 2026-12-11 |
| 2 | Scanner | done | 2026-12-11 |
| 3 | Parser | implemented; learning review pending | |
| 4 | Database and writer | implemented; learning review pending | |
| 5 | Resolver | implemented; learning review pending | |
| 6 | First MCP tools | implemented; learning review pending | |
| 7 | Chunks and embeddings | implemented; learning review pending | |
| 8 | Retrieval | implemented; learning review pending | |
| 9 | Incremental re-indexing | done | 2026-12-20 |
| 10 | Benchmark | done | 2026-12-20 |
| 11 | Finish (README + demo) | done | 2026-12-20 |

---

## The big picture

The project has two halves:

- **Indexing (the map maker):** read every Python file in a repository, understand its structure (functions, classes, imports, who calls whom) and store it in PostgreSQL with pgvector. Built once, updated when files change.
- **Answering (the librarian):** an AI client (Claude, Codex) connects through MCP and calls tools such as `find_symbol` or `find_references`. The server returns exact file paths and line numbers. The AI writes the explanation; the server only provides evidence.

Steps 0–5 build the map maker. Step 6 opens the library. Steps 7–9 make the librarian smarter. Steps 10–11 prove it works.

---

## Step 0 — Setup

**Build**
- git repo, `.venv`, `pyproject.toml` with pytest, ruff, mypy configured.
- `docker-compose.yml` running PostgreSQL with the pgvector extension.
- Folder layout from `AGENTS.md`, `docs/devlog.md`, an empty test that passes.

**How it works**
Automatic checks (tests, lint, types) are the definition of "done" for every later step. They are how Codex knows it finished and how I know nothing broke.

**Done when**
- `pytest`, `ruff check .`, `mypy src` all run clean.
- `docker compose up -d` starts PostgreSQL and `CREATE EXTENSION vector;` works.

**Understand**
1. What does each tool (pytest, ruff, mypy) catch that the others don't?
2. Why run the database in Docker instead of installing it directly?

---

## Step 1 — Fixture repo

**Build**
A tiny fake project in `tests/fixtures/sample_repo/` (about 5 files) containing:
- imports between modules, including one aliased import (`import x as y`) and one relative import;
- a class with a decorated method;
- one function called from two different files;
- one method call through an object (`obj.method()`);
- one file with an intentional syntax error;
- a `.env` file and an excluded folder (e.g. `venv/`) that must be ignored.
Also a short `tests/fixtures/EXPECTED.md` listing the correct answers (symbols, line ranges, who calls whom).

**How it works**
Every later test checks the system against answers I already know for certain.

**Done when**
`EXPECTED.md` lists every symbol with its 1-based line range and every call relationship.

**Understand**
1. Why test on a tiny fake repo before a big real one?
2. Which fixture file tests which future feature?

---

## Step 2 — Scanner (`src/codeintel/scanner.py`)

**Build**
A function that takes a root path and returns a list of file records: repo-relative path, content bytes, SHA-256 hash, line count.

**How it works**
- Walks the folder tree, pruning excluded folders (`.git`, `venv`, `__pycache__`, `node_modules`, `build`, `dist`, ...).
- Keeps only `.py` files; skips secret-like files and files above a size cap, recording why.
- Resolves every path and refuses anything outside the root (path traversal and symlink protection).
- Reads bytes and hashes them so later runs can detect unchanged files.

**Done when**
Tests prove: excluded folders and `.env` are skipped, a symlink pointing outside the root is refused, hashes are stable across runs, oversized files are skipped with a reason.

**Understand**
1. What is the hash used for later?
2. Show an example path that would escape the root, and how the check stops it.
3. Why prune folders during the walk instead of filtering afterwards?

---

## Step 3 — Parser (`src/codeintel/parsing/`)

**Build**
Tree-sitter parsing of each file into: symbols (functions, async functions, classes, methods), imports, and call sites — each with 1-based line numbers. Dataclasses in `models.py`.

**How it works**
- Tree-sitter turns source bytes into a syntax tree of nested nodes (`class_definition` containing `function_definition`, etc.).
- A recursive walk keeps a **scope**: inside `class Cart`, method `total` gets the qualified name `module.Cart.total`.
- Tree-sitter rows start at 0, so add 1. For decorated definitions, the start line is the first decorator.
- Import nodes give module, imported name, alias and whether it is relative.
- `call` nodes give call sites: the called name, the line, and the enclosing symbol (the caller).
- Files with syntax errors still produce a partial tree; record `parse_status` and the error count, never crash.

**Done when**
Parsing the fixture repo matches `EXPECTED.md` exactly, including the decorated method and the broken file.

**Understand**
1. What is a syntax tree? Draw the tree for a small class with one method.
2. How does the scope produce qualified names?
3. Why does the decorator change the start line?
4. Why Tree-sitter instead of Python's built-in `ast` module? (Hint: broken files, other languages.)

---

## Step 4 — Database and writer (`src/codeintel/index/`)

**Build**
The schema from blueprint section 5 as a migration, a connection helper, and a writer that stores one file's parse results.

**How it works**
- Tables: repositories, files, symbols, imports, symbol_refs, chunks.
- For each file, in **one transaction**: delete that file's old rows, insert the new ones, commit. A failure rolls back only that file.
- Foreign keys with `ON DELETE CASCADE` remove a file's symbols, imports and chunks automatically.

**Done when**
Indexing the fixture repo twice gives identical row counts (idempotent), and a simulated failure on one file leaves other files intact.

**Understand**
1. What does idempotent mean, and how does delete-then-insert achieve it?
2. What exactly happens to related rows when a file row is deleted?
3. Why use parameterised queries instead of building SQL strings?

---

## Step 5 — Resolver (`src/codeintel/index/resolver.py`)

**Build**
A second pass over the whole repo that links imports to files and call sites to symbols, storing `symbol_refs` with a `resolution` kind.

**How it works**
- Build a map from module names to files (`payments/service.py` -> `payments.service`).
- Link each import to the file it points to, when it is inside the repo.
- For each call site, try in order:
  1. **exact** — the name is defined in the same file or enclosing scope;
  2. **import_resolved** — the name was imported (follow the alias to the source file and symbol);
  3. **name_match** — only a method name matches (`obj.process_payment()`), the receiver's type is unknown;
  4. **unresolved** — dynamic calls (`getattr`), callbacks, external libraries.

**Done when**
Resolved references on the fixture repo match `EXPECTED.md`, each with the correct resolution kind.

**Understand**
1. Why must resolution be a second pass after all files are written?
2. Give one call that can only be `name_match` and explain why.
3. Name three Python features that static analysis can never fully resolve.

---

## Step 6 — First MCP tools (`src/codeintel/server.py`)

**Build**
An MCP server (official Python SDK, stdio) with `find_symbol`, `read_file`, `get_file_dependencies`. Connect a real client and run queries on the fixture repo, then on a real open-source repo.

**How it works**
- Each tool is a Python function; type hints become the input schema and the docstring tells the AI when to use it.
- The client sends a JSON-RPC request, the function queries the database, and returns paths and line ranges.
- Every tool clamps its limits, validates paths, and returns clear errors.

**Done when**
A real client calls all three tools and gets correct answers; tool tests cover bad arguments and out-of-root paths. Record a short clip.

**Understand**
1. Walk through one tool call from the AI's question to the returned JSON.
2. Why are tool docstrings as important as prompts?
3. Why does the server return evidence instead of writing the explanation itself?

---

## Step 7 — Chunks and embeddings (`chunking.py`, `embeddings.py`)

**Build**
One chunk per function, method or class, with a context header and split identifiers; embeddings stored in pgvector with the model name.

**How it works**
- Chunk text starts with a header such as `file: payments/service.py | class: Cart | def total(self, items)`.
- Identifiers are split into words (`processPayment`, `process_payment` -> "process payment") in `search_text` for keyword search.
- Oversized symbols are split at block boundaries and keep their parent symbol.
- Embeddings are created in batches; unchanged chunks (same hash) are not re-embedded.

**Done when**
Every symbol in the fixture repo has a chunk with a vector and model name; re-running embeds nothing new.

**Understand**
1. Why do whole-function chunks beat fixed-size chunks for code?
2. What does the header add to the embedding?
3. Why store the embedding model name with each vector?

---

## Step 8 — Retrieval (`src/codeintel/retrieval/`)

**Build**
Keyword, semantic and structural search, Reciprocal Rank Fusion, and the `search_code` and `find_references` tools.

**How it works**
- **Keyword:** PostgreSQL full-text search (`'simple'` config) on `search_text`, plus trigram similarity on symbol names for typos.
- **Semantic:** embed the query and find the nearest chunks with pgvector cosine distance.
- **Structural:** if the query names a real symbol, put its definition at the top.
- **Fusion:** RRF combines the ranked lists using rank positions only (k = 60), then removes overlapping results.

**Done when**
Each mode works alone (needed for the benchmark) and fused; `find_references` returns resolution kinds.

**Understand**
1. Give one query each that keyword, semantic and structural search would win.
2. Why does RRF use ranks instead of scores?
3. How is this the same as, and different from, the retrieval in Knowvia?

---

## Step 9 — Incremental re-indexing

**Build**
A `reindex` command that updates only what changed.

**How it works**
- Compare file hashes: unchanged -> skip; changed or new -> re-parse, rewrite, re-embed changed chunks; deleted -> delete the file row.
- Re-resolve the changed files **and the files that import them**.
- If the parser or embedding model version changed, do a full rebuild.

**Done when**
Editing one fixture file and re-indexing touches only that file and its importers; results match a full rebuild.

**Understand**
1. Why must files that import a changed file be re-resolved?
2. Why is mixing embedding model versions dangerous?

---

## Step 10 — Benchmark (`benchmark/`)

**Build**
30–50 questions about a well-known open-source Python repo at a pinned commit, with answers I verified myself; a script reporting Recall@5, MRR, line-location accuracy and latency for each search mode.

**How it works**
Each question lists the relevant file and symbol. The script runs every mode, checks whether the right symbol appears in the top 5 and at what rank, and writes a results table.

**Done when**
The ablation table is filled with real numbers and committed with the method and limitations.

**Understand**
1. What do Recall@5 and MRR each tell you?
2. What can this benchmark not prove? (one repo, questions written by me, small sample)

---

## Step 11 — Finish

**Build**
README with architecture diagram, setup, tool examples, results table and limitations; a 2-minute demo video; clean `docker compose up` setup from a fresh clone.

**Done when**
Someone else can clone, run and try it using only the README.

**Understand**
1. Explain the whole project in 2 minutes, out loud.
2. Answer the interview questions in blueprint section 13 without notes.
