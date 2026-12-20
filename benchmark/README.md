# Requests benchmark

The benchmark uses 30 questions against Requests commit
`b25c87d7cb8d6a18a37fa12442b5f883f9e41741` (v2.32.5).
Both measured runs indexed 36 Python files and 1,030 chunks, including tests.
Both used the real local `BAAI/bge-small-en-v1.5` model at revision
`aa8f8b060edb00e03bfdd08813a2949946c8ba55` with 384-dimensional vectors.

## Before and after

| Mode | Recall@5 before | Recall@5 after | MRR@5 before | MRR@5 after |
| --- | ---: | ---: | ---: | ---: |
| Keyword | 3.3% | 3.3% | 0.033 | 0.033 |
| Semantic | 66.7% | 66.7% | 0.466 | 0.466 |
| Structural | 0.0% | 16.7% | 0.000 | 0.167 |
| Hybrid | 50.0% | 60.0% | 0.231 | 0.390 |

Hybrid improved from 15 to 18 correct symbols in the top five. Semantic still
found more, with 20 correct symbols. Hybrid exact line accuracy rose from 16.7%
to 33.3%, and full answer coverage across returned chunks rose from 40.0% to 50.0%.
The hybrid median latency was 73.4 ms before and 78.0 ms after. Its p95 rose from
93.5 ms to 354.7 ms. These single-run timings are insufficient to attribute a
latency change to the ranking patch.

The [baseline report](results-bge.md) and [updated report](results-bge-explicit.md)
contain all metrics. The corresponding [baseline JSON](results-bge.json) and
[updated JSON](results-bge-explicit.json) preserve every ranked result and timing.

## What changed and what we learned

- Structural matches previously received automatic priority in hybrid search.
  Ordinary words such as `request`, `send`, and `hook` matched symbols and pushed
  relevant semantic results down. Priority now requires an explicit name, such
  as a dotted name, a backtick-delimited identifier, or an entire identifier query.
- Dotted suffix matching lets `Session.prepare_request` find
  `src.requests.sessions.Session.prepare_request`. Q01 improved from a structural
  miss to rank 1. Q04's expected `register_hook` method entered hybrid's top five
  at rank 5 after previously being absent.
- Keyword search returned nothing for 21 questions in the baseline. Full-sentence
  questions interact poorly with the current conjunctive full-text query and
  whole-query symbol similarity. This experiment did not tune keyword retrieval.
- Exact full-function line ranges penalize correct split chunks. We retained that
  metric and added chunk coverage, which requires the union of correct-symbol
  hits in the top five to cover every line in the answer. The original JSON was
  rescored with the same coverage rule for a fair comparison.
- Semantic search still has the best Recall@5 and MRR@5 on this set. Fusion alone
  does not guarantee better retrieval. The improved hybrid still misses 12 of 30
  expected symbols in its first five results.

## Method and limitations

Each mode uses up to 80 candidates and returns five results after the production
fusion and overlap-removal logic. Hybrid uses RRF with k=60. A correct result must
match the expected repository-relative path and qualified symbol. MRR is truncated
at five because only five results are recorded. Exact line accuracy checks the
first correct-symbol result against both expected bounds. Chunk coverage can join
adjacent or overlapping ranges belonging to that same symbol.

The runner measures retrieval latency including query embedding, excluding model
initialization, indexing, connection setup, and MCP transport. Each question is
measured once per mode, in keyword, semantic, structural, hybrid order. There is
no explicit warm-up, repeated-trial estimate, or hardware-normalized comparison.
Earlier queries can warm caches for later queries.

The questions and candidate answers were authored with assistant help. All 30
symbol locations were checked against the actual index, and Q01, Q03, and Q24
were spot-checked against the pinned method bodies. Other questions have not had
an independent semantic review. Each question currently accepts one target symbol,
so alternative useful locations may count as misses. Several questions share a
target. Tests and large class chunks can compete with implementation methods.

The same 30 questions informed the ranking change and measured its improvement.
Treat these as development-set results from one repository. A separate question
set or repository is needed to assess generalization. There is no universal
passing Recall@5 threshold. These measurements establish a reproducible baseline
and show remaining failure cases.

## Reproduce

Use the project's Python environment and a PostgreSQL database with the vector
and pg_trgm extensions available. Configure standard PGHOST, PGPORT, PGDATABASE,
and PGUSER settings and provide the password securely. The indexing login needs
permission to create and write its index tables in the selected schema.

Run from the Code Atlas root in PowerShell, using an external checkout path.

```powershell
git clone --branch v2.32.5 --depth 1 https://github.com/psf/requests.git ..\requests-benchmark
git -C ..\requests-benchmark rev-parse HEAD
.\.venv\Scripts\python -m codeintel.cli ..\requests-benchmark --embed
.\.venv\Scripts\python -m benchmark.run ..\requests-benchmark --output benchmark/results-local.json
.\.venv\Scripts\python -m benchmark.score benchmark/results-local.json
```

The runner requires the pinned commit, a clean checkout, and an index whose file
hashes and parser/model versions match. Output must be a new path outside the
Requests checkout. It never imports or executes indexed source files.

The saved baseline captures retrieval before explicit-symbol priority was added.
Running the current code reproduces the updated algorithm. Historical timings
will vary by machine and cache state.

## Validation

The final change passed the full PostgreSQL suite with 53 tests passed and one
Windows symlink-permission skip. Ruff passed. Mypy passed for source and benchmark
modules. Both real-model runs produced 120 observations and all 30 expected
symbol locations matched the index. Disposable database containers and test
logins were removed after the runs.
