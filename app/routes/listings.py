"""
/api/listings: games people sell. Reading is open to everyone; creating and changing needs
a logged-in user, and only the seller changes their listing.
New listings and new photos are sent as multipart/form-data (fields + "photos" files).
"""
from flask import Blueprint, jsonify, request

from app.routes.auth import current_user, login_required
from app.routes.params import choice_arg, int_arg, platforms_arg, text_arg
from app.services import collection_service, igdb_game_service, listing_service
from app.services.igdb_game_service import IGDBGameError
from app.services.listing_service import ListingError

bp = Blueprint("listings", __name__, url_prefix="/api/listings")


@bp.errorhandler(ListingError)
def listing_error(e):
    return jsonify(error=e.code), e.status


def uploaded_photos():
    return [f.read() for f in request.files.getlist("photos") if f and f.filename]


@bp.get("")
def for_game_or_all():
    """
    /api/listings?game_id=12: that game's listings everyone can see (a list).
    /api/listings?platform=PS5,Switch&sort=newest|price_asc|price_desc&page=1&per_page=48&kind=game|hardware: every
    active listing, paged (the market tab); kind: only games, or only consoles.
    """
    game_id = int_arg("game_id", None, minimum=1)
    if game_id:
        return jsonify(listing_service.listings_for_game(game_id))
    return jsonify(listing_service.browse(
        platforms_arg(), choice_arg("sort", "newest", listing_service.BROWSE_SORTS),
        int_arg("page", 1, minimum=1), int_arg("per_page", 48, minimum=1, maximum=100),
        kind=text_arg("kind") if text_arg("kind") in ("game", "hardware") else None,
    ))


@bp.get("/in-demand")
def in_demand():
    """The games most users wish for (from MIN_WISHERS up), for /sell (collection_service.in_demand)"""
    return jsonify(collection_service.in_demand())


@bp.get("/mine")
@login_required
def mine():
    return jsonify(listing_service.my_listings(current_user()["id"]))


@bp.get("/<int:listing_id>")
def get(listing_id):
    user = current_user()
    listing = listing_service.get_listing(listing_id, viewer_id=user["id"] if user else None)
    if listing is None:
        raise ListingError("not_found", 404)
    return jsonify(listing)


@bp.post("")
@login_required
def create():
    form = request.form
    # an edition we don't have yet: only one of the game's IGDB editions (never a typed name)
    new_edition = (form.get("new_edition") or "").strip() or None
    if new_edition:
        try:
            options = igdb_game_service.edition_options(form.get("game_id"))
        except IGDBGameError:
            raise ListingError("igdb_unavailable", 503)
        except (ValueError, TypeError):
            raise ListingError("game_invalid")
        if new_edition not in options:
            raise ListingError("edition_invalid")
    listing = listing_service.create_listing(
        current_user()["id"], form.get("game_id"), form.get("edition_id"), form.get("price"),
        form.get("condition"), form.get("description"), uploaded_photos(), new_edition=new_edition,
    )
    return jsonify(listing), 201


@bp.patch("/<int:listing_id>")
@login_required
def update(listing_id):
    changes = request.get_json(silent=True) or {}
    return jsonify(listing_service.update_listing(current_user()["id"], listing_id, changes))


@bp.post("/<int:listing_id>/photos")
@login_required
def add_photos(listing_id):
    return jsonify(listing_service.add_photos(current_user()["id"], listing_id, uploaded_photos()))


@bp.delete("/<int:listing_id>/photos/<int:photo_id>")
@login_required
def delete_photo(listing_id, photo_id):
    return jsonify(listing_service.delete_photo(current_user()["id"], listing_id, photo_id))
