from dataclasses import replace

from recommendations.recsys.content import CONTENT_CANDIDATE_LIMIT, rank_content
from recommendations.recsys.hybrid import CANDIDATE_LIMIT, fuse_recommendations
from recommendations.recsys.item_item import rank_item_item
from recommendations.recsys.meta import catalog_item_ids, item_meta, rated_item_ids
from recommendations.recsys.popularity import rank_popularity
from recommendations.recsys.types import (
    DEFAULT_LIMIT, POSITIVE_RATING_THRESHOLD, RatingEvent, RecommendResult,
)
from recommendations.recsys.user_cf import rank_user_user


EMPTY_MESSAGE = 'No unseen movies are available to recommend.'


def _hybrid(
    ratings: list[RatingEvent], user_id: int, rated: set[int], limit: int,
) -> RecommendResult | None:
    if not any(r.user_id == user_id and r.score >= POSITIVE_RATING_THRESHOLD for r in ratings):
        return None

    meta = item_meta(ratings)
    genres = {r.item_id: r.genres for r in ratings if r.genres}
    movies = {
        item_id: {'title': title, 'genres': '|'.join(genres.get(item_id, ()))}
        for item_id, (title, _) in meta.items()
    }
    cf = rank_item_item(ratings, user_id, exclude_item_ids=rated, limit=CANDIDATE_LIMIT)
    content = rank_content(
        movies, ratings, user_id, exclude_item_ids=rated, limit=CONTENT_CANDIDATE_LIMIT,
    )
    if not content:
        return RecommendResult(items=tuple(cf[:limit]), method='item_item') if cf else None

    ranked = fuse_recommendations(cf, content, limit=limit) if cf else content[:limit]
    items = tuple(
        replace(row, title=meta[row.item_id][0], poster_url=meta[row.item_id][1])
        for row in ranked
    )
    return RecommendResult(items=items, method='hybrid_rrf' if cf else 'content')


def recommend(
    ratings: list[RatingEvent],
    user_id: int,
    limit: int = DEFAULT_LIMIT,
    cf: str = 'hybrid',
) -> RecommendResult:
    rated = rated_item_ids(ratings, user_id)
    if not (catalog_item_ids(ratings) - rated):
        return RecommendResult(items=(), method='empty', message=EMPTY_MESSAGE)

    if cf == 'hybrid':
        result = _hybrid(ratings, user_id, rated, limit)
        if result:
            return result
    else:
        rank = rank_user_user if cf == 'user_user' else rank_item_item
        items = rank(ratings, user_id, exclude_item_ids=rated, limit=limit)
        if items:
            method = 'collaborative_filtering' if cf == 'user_user' else 'item_item'
            return RecommendResult(items=tuple(items), method=method)

    popular = rank_popularity(ratings, exclude_item_ids=rated, limit=limit)
    if popular:
        return RecommendResult(items=tuple(popular), method='fallback_popular')

    return RecommendResult(items=(), method='empty', message=EMPTY_MESSAGE)
