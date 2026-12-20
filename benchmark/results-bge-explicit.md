# Requests retrieval benchmark

Commit `b25c87d7cb8d6a18a37fa12442b5f883f9e41741`. 30 questions. Embedding model `BAAI/bge-small-en-v1.5` at `aa8f8b060edb00e03bfdd08813a2949946c8ba55`.

| Mode | Recall@5 | MRR@5 | Exact lines@5 | Chunk coverage@5 | Median latency | p95 latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| keyword | 3.3% | 0.033 | 0.0% | 3.3% | 35.1 ms | 254.0 ms |
| semantic | 66.7% | 0.466 | 23.3% | 46.7% | 26.0 ms | 37.8 ms |
| structural | 16.7% | 0.167 | 16.7% | 16.7% | 8.5 ms | 21.4 ms |
| hybrid | 60.0% | 0.390 | 33.3% | 50.0% | 78.0 ms | 354.7 ms |

Recall counts the first five results. A hit must match the expected file and symbol. MRR averages the reciprocal rank of the first hit, with zero for a miss. Exact line accuracy requires the first correct symbol hit to match both line bounds. Chunk coverage counts questions where the top five hits for the correct symbol together cover every answer line. A missed symbol counts against both measures.

Latency covers one retrieval per question and mode, including query embedding where used. It excludes model loading, indexing, and connection setup. Timings describe this run on one machine. Quality results describe one repo and one answer set.
