"""Fuse ranks because collaborative and content scores use different scales."""

from __future__ import annotations

from recommendations.recsys.types import DEFAULT_LIMIT, Recommendation

RRF_K = 60  # Cormack, Clarke, and Büttcher (2009)
CANDIDATE_LIMIT = 50


def reciprocal_rank_fusion(
    ranked_lists: list[list[int]],
    k: int = RRF_K,
    limit: int = DEFAULT_LIMIT,
) -> list[tuple[int, float]]:
    scores: dict[int, float] = {}
    for ranking in ranked_lists:
        for rank, item_id in enumerate(ranking, start=1):
            scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda row: (-row[1], row[0]))[:limit]


def fuse_recommendations(
    cf_items: list[Recommendation],
    content_items: list[Recommendation],
    limit: int = DEFAULT_LIMIT,
    rrf_k: int = RRF_K,
) -> list[Recommendation]:
    fused = reciprocal_rank_fusion(
        [[row.item_id for row in cf_items], [row.item_id for row in content_items]],
        k=rrf_k,
        limit=limit,
    )
    reasons = {row.item_id: row.reason for row in cf_items}
    for row in content_items:
        if row.item_id in reasons:
            reasons[row.item_id] = 'Matches both rating patterns and titles or genres you like'
        else:
            reasons[row.item_id] = row.reason
    return [
        Recommendation(
            item_id=item_id,
            score=score,
            reason=reasons[item_id],
        )
        for item_id, score in fused
    ]
