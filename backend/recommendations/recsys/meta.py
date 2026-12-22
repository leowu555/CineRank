from recommendations.recsys.types import RatingEvent


def item_meta(ratings: list[RatingEvent]) -> dict[int, tuple[str, str | None]]:
    """Keep the latest nonempty value for each field, even across partial ratings."""
    meta: dict[int, tuple[str, str | None]] = {}
    for event in ratings:
        title, poster = meta.get(event.item_id, ('', None))
        meta[event.item_id] = (event.title or title, event.poster_url or poster)
    return meta


def rated_item_ids(ratings: list[RatingEvent], user_id: int) -> set[int]:
    return {event.item_id for event in ratings if event.user_id == user_id}


def catalog_item_ids(ratings: list[RatingEvent]) -> set[int]:
    return {event.item_id for event in ratings}
