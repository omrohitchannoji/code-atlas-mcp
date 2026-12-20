"""Reciprocal Rank Fusion (k=60) with deterministic overlap removal."""

from dataclasses import replace

from codeintel.retrieval import SearchHit


def fuse_results(
    ranked_lists: list[list[SearchHit]],
    limit: int = 20,
    prioritize_structural: bool = True,
) -> list[SearchHit]:
    scores: dict[tuple[str, int, int], float] = {}
    hits: dict[tuple[str, int, int], SearchHit] = {}
    for ranked in ranked_lists:
        seen: set[tuple[str, int, int]] = set()
        for rank, hit in enumerate(ranked, 1):
            key = hit.location
            if key in seen:
                continue
            seen.add(key)
            scores[key] = scores.get(key, 0.0) + 1 / (60 + rank)
            if key in hits:
                methods = tuple(sorted(set(hits[key].matched_by + hit.matched_by)))
                hits[key] = replace(
                    hits[key], matched_by=methods,
                    explicit_symbol=hits[key].explicit_symbol or hit.explicit_symbol,
                )
            else:
                hits[key] = hit
    ordered = sorted(
        hits,
        key=lambda key: (
            -(prioritize_structural and hits[key].explicit_symbol),
            -scores[key],
            key,
        ),
    )
    result: list[SearchHit] = []
    for key in ordered:
        candidate = hits[key]
        if any(
            h.path == candidate.path
            and h.start_line <= candidate.end_line
            and candidate.start_line <= h.end_line
            for h in result
        ):
            continue
        result.append(candidate)
        if len(result) >= max(1, min(limit, 20)):
            break
    return result
