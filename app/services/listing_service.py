"""
The pre-owned marketplace: games people sell (Listing) with their photos.
Only the seller changes a listing. A listing always has MIN_PHOTOS..MAX_PHOTOS photos.
"""
from decimal import Decimal, InvalidOperation

from sqlalchemy import String, case, cast, func, select, tuple_

from app.models import NOW, Conversation, Game, GameEdition, Listing, ListingPhoto, Platform, Store, StoreProduct, User, fields
from app.services.common import card_cover, card_group, page_result
from app.services.photo_storage import PhotoError, process_photo, storage
from app.services.rating_service import check_not_blocked, summaries
from core.editions import key_of_edition_name
from db import json_value, session

CONDITIONS = ("new", "like_new", "good", "fair", "poor")
STATUSES = ("active", "reserved", "sold", "removed")
VISIBLE = ("active", "reserved")      # shown to everyone; sold / removed only to the seller
MIN_PHOTOS, MAX_PHOTOS = 3, 10
MIN_PRICE, MAX_PRICE = Decimal("0.50"), Decimal("10000")
MAX_DESCRIPTION = 2000

BROWSE_SORTS = ("newest", "price_asc", "price_desc")

# Listings of a blocked seller (moderation) aren't shown to anyone
SELLER_ACTIVE = Listing.user_id.in_(select(User.id).where(User.is_active))


class ListingError(Exception):
    """A problem the seller can fix; `code` is translated by the page."""

    def __init__(self, code, status=400):
        super().__init__(code)
        self.code = code
        self.status = status


# --- reading ------------------------------------------------------------------------------

def as_dicts(listings):
    """
    Listings as the API sends them: the listing, its game / edition / platform, the seller
    (with their rating; never the email) and the photos with their URLs.
    """
    ratings = summaries([l.user_id for l in listings])
    result = []
    for l in listings:
        rating, count = ratings.get(l.user_id, (None, 0))
        result.append(fields(
            l, "id", "user_id", "game_id", "edition_id", "price", "condition", "description", "status",
            "created_at", "updated_at", "sold_at", "removed_by_moderator",
            title=l.game.title, platform=l.game.platform.code, platform_name=l.game.platform.name,
            edition=l.edition.name if l.edition else None,
            seller_username=l.seller.username, seller_name=l.seller.display_name, seller_avatar=l.seller.avatar,
            seller_since=json_value(l.seller.created_at), seller_rating=rating, seller_rating_count=count,
            photos=[fields(p, "id", "listing_id", "position", "photo_key", "thumb_key",
                           url=storage.url(p.photo_key), thumb_url=storage.url(p.thumb_key)) for p in l.photos],
        ))
    return result


def _listings(*conditions, order_by):
    with session() as s:
        return as_dicts(s.scalars(select(Listing).where(*conditions).order_by(*order_by)).unique().all())


def listings_for_game(game_id):
    """The game's listings everyone can see (active first, cheapest first), each with its photos."""
    return _listings(Listing.game_id == game_id, Listing.status.in_(VISIBLE), SELLER_ACTIVE,
                     order_by=(case((Listing.status == "active", 0), else_=1), Listing.price, Listing.id))


def listings_of_user(user_id):
    """A seller's listings everyone can see (their profile page), newest first."""
    return _listings(Listing.user_id == user_id, Listing.status.in_(VISIBLE), SELLER_ACTIVE,
                     order_by=(Listing.created_at.desc(),))


def my_listings(user_id):
    """The seller's own listings (all but removed), newest first."""
    return _listings(Listing.user_id == user_id, Listing.status != "removed", order_by=(Listing.created_at.desc(),))


def get_listing(listing_id, viewer_id=None):
    """
    A listing with its photos, or None if this viewer can't see it: sold / removed listings are
    only shown to their seller and to the people who talked to the seller about them (a buyer
    can still see what they bought).
    """
    with session() as s:
        listing = s.get(Listing, listing_id)
        if not listing:
            return None
        talked = viewer_id and s.scalar(select(Conversation.id).where(
            Conversation.listing_id == listing_id, Conversation.buyer_id == viewer_id).limit(1))
        if listing.status not in VISIBLE and listing.user_id != viewer_id and not talked:
            return None
        if not listing.seller.is_active and listing.user_id != viewer_id and not (listing.seller.deleted_at and talked):
            return None                       # a blocked seller's listing (a deleted one's: for who talked to them)
        return as_dicts([listing])[0]


def browse(platforms: list[str] | None = None, sort: str = "newest", page: int = 1, per_page: int = 48,
           kind: str | None = None) -> dict:
    """
    The market tab: one card per game and edition users sell, across platforms (user, 2026-10-14:
    every list, like the catalogue): the platform with the newest listing (or the cheapest copy) is
    the card, the others its `alternatives` (platform chips). Each platform's group has its active
    listings, cheapest first. Cards with the newest listing first, or by their cheapest price; paged
    by card. kind: "game", "hardware" (consoles: core/hardware.py) or None for both.
    platforms: only these platforms' copies (several at once, user 2026-12-20); none = every platform.
    """
    used = (select(Listing.edition_id, func.min(Listing.price).label("min_price"),
                   func.max(Listing.created_at).label("newest"))
            .where(Listing.status == "active", Listing.edition_id.is_not(None), SELLER_ACTIVE)
            .group_by(Listing.edition_id).subquery())
    card = case((Game.kind == "game", func.coalesce(Game.card_key, Game.normalized_title)),     # common.CARD_KEY
                else_=Game.normalized_title + "@" + cast(Game.platform_id, String))
    editions = (select(GameEdition, Game, Platform, used.c.min_price, used.c.newest, card.label("card_key"))
                .join(used, used.c.edition_id == GameEdition.id)
                .join(Game, Game.id == GameEdition.game_id).join(Platform, Platform.id == Game.platform_id))
    if platforms:
        editions = editions.where(Platform.code.in_(platforms))
    if kind == "game":
        editions = editions.where(Game.kind == "game")
    elif kind == "hardware":
        editions = editions.where(Game.kind != "game")
    found = editions.with_only_columns(card.label("card_key"), GameEdition.edition_key, used.c.min_price,
                                       used.c.newest, Game.title).subquery()
    cards = (select(found.c.card_key, found.c.edition_key, func.min(found.c.min_price).label("min_price"),
                    func.max(found.c.newest).label("newest"), func.min(found.c.title).label("title"))
             .group_by(found.c.card_key, found.c.edition_key)).subquery()
    sort = sort if sort in BROWSE_SORTS else "newest"
    last = (cards.c.title, cards.c.card_key, cards.c.edition_key)
    order = {"newest": (cards.c.newest.desc(), *last),
             "price_asc": (cards.c.min_price, *last),
             "price_desc": (cards.c.min_price.desc(), *last)}[sort]

    with session() as s:
        total = s.scalar(select(func.count()).select_from(cards))
        keys = s.execute(select(cards.c.card_key, cards.c.edition_key).order_by(*order)
                         .offset((page - 1) * per_page).limit(per_page)).all()
        lead = (used.c.newest.desc(),) if sort == "newest" else (used.c.min_price,)
        rows = s.execute(editions.where(tuple_(card, GameEdition.edition_key).in_([tuple(k) for k in keys]))
                         .order_by(*lead, GameEdition.id)).all() if keys else []
        ids = [row.GameEdition.id for row in rows]
        listings = as_dicts(s.scalars(select(Listing).where(Listing.status == "active", Listing.edition_id.in_(ids),
                                                          SELLER_ACTIVE)
                                      .order_by(Listing.price, Listing.created_at, Listing.id)).unique().all()) if ids else []
        # the stores' photos of these editions: the card shows the picture the other tabs show (common.card_cover)
        photos = {}
        for edition_id, store, image in s.execute(
                select(StoreProduct.edition_id, Store.slug, StoreProduct.image_url).join(Store)
                .where(StoreProduct.edition_id.in_(ids), StoreProduct.is_active, StoreProduct.condition == "new",
                       StoreProduct.image_url.is_not(None))
                .order_by(StoreProduct.id)).all() if ids else []:
            photos.setdefault(edition_id, []).append({"store": store, "image": image})
    by_card = {}
    for edition, game, platform_, _, _, card_key in rows:
        by_card.setdefault((card_key, edition.edition_key), []).append(card_group(
            {"edition_id": edition.id, "game_id": game.id, "title": game.title,
             "edition_key": edition.edition_key, "edition": edition.name, "card_key": card_key,
             "console": platform_.code, "platform_name": platform_.name, "kind": game.kind},
            [], image=game.image_url, cover=card_cover({"cover_image_id": game.cover_image_id}, photos.get(edition.id, [])),
            listings=[l for l in listings if l["edition_id"] == edition.id]))
    groups = [{**first, "alternatives": others} for first, *others in (by_card[tuple(k)] for k in keys)]
    return page_result(page, per_page, total, groups=groups)


def used_summaries(edition_ids):
    """
    {edition_id: {count, price, listing_id}}: the active listings of these editions, for the
    "Used" button on catalogue cards: how many, the lowest price and that listing.
    """
    if not edition_ids:
        return {}
    ranked = select(
        Listing.edition_id, Listing.price, Listing.id,
        func.count().over(partition_by=Listing.edition_id).label("count"),
        func.row_number().over(partition_by=Listing.edition_id, order_by=(Listing.price, Listing.id)).label("rn"),
    ).where(Listing.status == "active", Listing.edition_id.in_(edition_ids), SELLER_ACTIVE).subquery()
    with session() as s:
        rows = s.execute(select(ranked).where(ranked.c.rn == 1)).all()
    return {r.edition_id: {"count": r.count, "price": json_value(r.price), "listing_id": r.id} for r in rows}


# --- changing -----------------------------------------------------------------------------

def create_listing(user_id, game_id, edition_id, price, condition, description, photos, new_edition=None):
    """
    photos: the uploaded files' bytes. Returns the new listing. new_edition: the name of an edition
    we don't have yet, one of the game's IGDB editions (checked by the caller against
    igdb_game_service.edition_options), created with the listing.
    """
    check_not_blocked(user_id, ListingError)       # a rating overdue: rate first
    checked = _checked_fields(price, condition, description)
    game_id, edition_id = _checked_game(game_id, edition_id)
    if not MIN_PHOTOS <= len(photos) <= MAX_PHOTOS:
        raise ListingError("photo_count")
    processed = [_process(data) for data in photos]   # all checked before anything is saved

    saved = []
    try:
        with session() as s:
            if new_edition:
                edition_id = _edition_named(s, game_id, new_edition)
            listing = Listing(user_id=user_id, game_id=game_id, edition_id=edition_id, **checked)
            s.add(listing)
            s.flush()
            saved = _store_photos(listing, processed, first_position=0)
            listing_id = listing.id
    except Exception:
        for key in saved:             # the listing wasn't saved: don't keep its files
            storage.delete(key)
        raise
    return get_listing(listing_id, viewer_id=user_id)


def update_listing(user_id, listing_id, changes):
    """The seller changes price / condition / description / status."""
    with session() as s:
        listing = _own_listing(s, user_id, listing_id)
        if listing.removed_by_moderator:
            raise ListingError("removed_by_moderator", 403)     # only a moderator can bring it back
        checked = _checked_fields(changes.get("price", listing.price), changes.get("condition", listing.condition),
                                  changes.get("description", listing.description))
        status = changes.get("status", listing.status)
        if status not in STATUSES:
            raise ListingError("status_invalid")
        for name, value in checked.items():
            setattr(listing, name, value)
        if status == "sold" and not listing.sold_at:
            listing.sold_at = NOW
        elif status != "sold":
            listing.sold_at = None
        listing.status, listing.updated_at = status, NOW
    return get_listing(listing_id, viewer_id=user_id)


def add_photos(user_id, listing_id, photos):
    with session() as s:
        listing = _own_listing(s, user_id, listing_id)
        if len(listing.photos) + len(photos) > MAX_PHOTOS:
            raise ListingError("photo_count")
    processed = [_process(data) for data in photos]
    saved = []
    try:
        with session() as s:
            listing = s.get(Listing, listing_id)
            first = max((p.position for p in listing.photos), default=-1) + 1
            saved = _store_photos(listing, processed, first_position=first)
    except Exception:
        for key in saved:
            storage.delete(key)
        raise
    return get_listing(listing_id, viewer_id=user_id)


def delete_photo(user_id, listing_id, photo_id):
    with session() as s:
        listing = _own_listing(s, user_id, listing_id)
        photo = next((p for p in listing.photos if p.id == photo_id), None)
        if photo is None:
            raise ListingError("not_found", 404)
        if len(listing.photos) <= MIN_PHOTOS:
            raise ListingError("photo_count")
        keys = photo.photo_key, photo.thumb_key
        listing.photos.remove(photo)          # delete-orphan: the row goes too
    for key in keys:
        storage.delete(key)
    return get_listing(listing_id, viewer_id=user_id)


# --- helpers ------------------------------------------------------------------------------

def _checked_fields(price, condition, description):
    try:
        price = Decimal(str(price)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        raise ListingError("price_invalid")
    if not price.is_finite() or not MIN_PRICE <= price <= MAX_PRICE:     # "NaN" gets past quantize()
        raise ListingError("price_invalid")
    if condition not in CONDITIONS:
        raise ListingError("condition_invalid")
    description = (description or "").strip() or None
    if description and len(description) > MAX_DESCRIPTION:
        raise ListingError("description_long")
    return {"price": price, "condition": condition, "description": description}


def _checked_game(game_id, edition_id):
    try:
        game_id = int(game_id)
        edition_id = int(edition_id) if edition_id not in (None, "") else None
    except (TypeError, ValueError):
        raise ListingError("game_invalid")
    with session() as s:
        if not s.get(Game, game_id):
            raise ListingError("game_invalid")
        edition = s.get(GameEdition, edition_id) if edition_id is not None else None
        if edition_id is not None and (edition is None or edition.game_id != game_id):
            raise ListingError("edition_invalid")
    return game_id, edition_id


def _edition_named(s, game_id, name):
    """The game's edition with this name's key (a store may have added it meanwhile), else a new one."""
    key = key_of_edition_name(name)
    edition = s.scalars(select(GameEdition).where(GameEdition.game_id == game_id, GameEdition.edition_key == key)).first()
    if edition is None:
        edition = GameEdition(game_id=game_id, edition_key=key, name=name[:200])
        s.add(edition)
        s.flush()
    return edition.id


def _store_photos(listing, processed, first_position):
    """
    Store the processed photos' files and add them to the listing (saved with the caller's
    session). Returns the stored keys, so the caller can delete the files if saving fails.
    """
    saved = []
    try:
        for offset, (photo, thumb) in enumerate(processed):
            keys = storage.save(f"listings/{listing.id}", photo), storage.save(f"listings/{listing.id}", thumb)
            saved += keys
            listing.photos.append(ListingPhoto(position=first_position + offset, photo_key=keys[0], thumb_key=keys[1]))
    except Exception:
        for key in saved:
            storage.delete(key)
        raise
    return saved


def _process(data):
    try:
        return process_photo(data)
    except PhotoError as e:
        raise ListingError(e.code)


def _own_listing(s, user_id, listing_id):
    """The seller's listing, to change; not while a purchase of it is under way (the buyer agreed to
    this price, condition and photos, and the copy is promised to them: cancelling comes first)."""
    listing = s.get(Listing, listing_id)
    if listing is None or (listing.user_id != user_id and listing.status not in VISIBLE):
        raise ListingError("not_found", 404)
    if listing.user_id != user_id:
        raise ListingError("not_yours", 403)
    if in_deal(s, listing.id):
        raise ListingError("listing_in_deal", 409)
    return listing


# A purchase under way: accepted by the seller, not yet completed or cancelled (chat_service.STEPS)
DEAL_UNDER_WAY = ("accepted", "sent", "problem")


def in_deal(s, listing_id):
    """Whether a purchase of this listing is under way (the listing is then reserved for that buyer)."""
    return s.scalar(select(Conversation.id).where(Conversation.listing_id == listing_id,
                                                  Conversation.deal_status.in_(DEAL_UNDER_WAY)).limit(1)) is not None
