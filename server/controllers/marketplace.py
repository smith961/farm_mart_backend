import hashlib
import re
import secrets
from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO
from time import time

from flask import Blueprint, current_app, g, jsonify, request, send_file
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.security import check_password_hash, generate_password_hash

from config import db
from models.animal import User
from models.marketplace import Farm, Listing, ListingPhoto, MarketplaceSession


marketplace = Blueprint("marketplace", __name__, url_prefix="/api")
COOKIE = "farm_mart_session"
SESSION_LIFETIME = 7 * 24 * 60 * 60
MAX_LISTING_PHOTOS = 4
MAX_PHOTO_BYTES = 5 * 1024 * 1024
MAX_LISTING_REQUEST_BYTES = MAX_LISTING_PHOTOS * MAX_PHOTO_BYTES + 64 * 1024
PRODUCE_UNITS = ("kg", "crate", "bunch", "bag", "basket", "dozen", "item")
EMAIL = re.compile(r"[a-z0-9.!#$&'*+/=_`{|}~^\-]+@[a-z0-9.\-]+\.[a-z]{2,}", re.IGNORECASE | re.ASCII)
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_hex(32))


def field(data, name, max_length):
    value = data.get(name)
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if len(value) > max_length or "\x00" in value or re.search(r"[\ud800-\udfff]", value):
        return ""
    return value


def cookie_options():
    return {
        "httponly": True,
        "secure": current_app.config["SESSION_COOKIE_SECURE"],
        "samesite": "Strict",
        "path": "/",
    }


def incoming_token_hash():
    token = request.cookies.get(COOKIE, "")
    if re.fullmatch(r"[0-9a-f]{64}", token):
        return hashlib.sha256(token.encode("ascii")).hexdigest()
    return None


def start_session(user_id):
    token = secrets.token_hex(32)
    now = int(time())
    db.session.execute(delete(MarketplaceSession).where(or_(
        MarketplaceSession.expires_at <= now,
        MarketplaceSession.token_hash == incoming_token_hash(),
    )))
    db.session.add(MarketplaceSession(
        token_hash=hashlib.sha256(token.encode("ascii")).hexdigest(),
        user_id=user_id,
        expires_at=now + SESSION_LIFETIME,
    ))
    return token


def session_user_id():
    token_hash = incoming_token_hash()
    if not token_hash:
        return None
    login = db.session.get(MarketplaceSession, token_hash)
    return login.user_id if login and login.expires_at > time() else None


def current_farm():
    user_id = session_user_id()
    return db.session.get(Farm, user_id) if user_id is not None else None


def farmer_json(farm):
    return {"id": farm.user_id, "farmName": farm.name} if farm else None


def session_response(farm, token, status=200):
    response = jsonify(farmer=farmer_json(farm), signedIn=True)
    response.set_cookie(COOKIE, token, max_age=SESSION_LIFETIME, **cookie_options())
    return response, status


def find_user(email):
    return db.session.scalars(
        select(User).where(func.lower(User.email) == email).order_by(User.id)
    ).first()


@marketplace.before_request
def read_body():
    if request.method not in {"POST", "PUT", "PATCH"}:
        return None
    if request.mimetype == "multipart/form-data" and request.endpoint in {
        "marketplace.publish_listing", "marketplace.edit_listing",
    }:
        return None
    if request.content_length is not None and request.content_length > 16 * 1024:
        return jsonify(error="The request is too large."), 413
    g.marketplace_body = request.get_json(silent=True)
    if not isinstance(g.marketplace_body, dict):
        return jsonify(error="Send a JSON object."), 400
    return None


@marketplace.errorhandler(RequestEntityTooLarge)
def reject_large_upload(_error):
    return jsonify(error="The upload is too large. Choose up to 4 photos, 5 MB each."), 413


@marketplace.after_request
def prevent_caching(response):
    response.headers["Cache-Control"] = "no-store"
    return response


@marketplace.get("/session")
def get_session():
    user_id = session_user_id()
    farm = db.session.get(Farm, user_id) if user_id is not None else None
    return jsonify(farmer=farmer_json(farm), signedIn=user_id is not None)


@marketplace.post("/farmers")
def register_farmer():
    body = g.marketplace_body
    farm_name = field(body, "farmName", 100)
    email = field(body, "email", 250).lower()
    password = body.get("password")
    if not farm_name or not EMAIL.fullmatch(email) or not isinstance(password, str) or not 8 <= len(password) <= 128:
        return jsonify(error="Enter a farm name, valid email, and a password of 8 to 128 characters."), 400
    if re.search(r"[\ud800-\udfff]", password):
        return jsonify(error="Enter a valid password."), 400
    if find_user(email):
        return jsonify(error="An account already uses that email. Log in to continue."), 409

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    user = User(email=email, created_at=now, updated_at=now)
    user.set_password(password)
    db.session.add(user)
    try:
        db.session.flush()
        farm = Farm(user_id=user.id, name=farm_name)
        db.session.add(farm)
        token = start_session(user.id)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify(error="An account already uses that email. Log in to continue."), 409
    return session_response(farm, token, 201)


@marketplace.post("/session")
def login_farmer():
    body = g.marketplace_body
    email = field(body, "email", 250).lower()
    password = body.get("password")
    if not email or not isinstance(password, str) or not 1 <= len(password) <= 128 or re.search(r"[\ud800-\udfff]", password):
        return jsonify(error="The email or password is incorrect."), 401
    user = find_user(email)
    if not user:
        check_password_hash(DUMMY_PASSWORD_HASH, password)
    if not user or not user.authenticate(password):
        return jsonify(error="The email or password is incorrect."), 401

    farm = db.session.get(Farm, user.id)
    token = start_session(user.id)
    db.session.commit()
    return session_response(farm, token)


@marketplace.delete("/session")
def logout_farmer():
    token_hash = incoming_token_hash()
    if token_hash:
        db.session.execute(delete(MarketplaceSession).where(MarketplaceSession.token_hash == token_hash))
        db.session.commit()
    response = current_app.response_class(status=204)
    response.delete_cookie(COOKIE, **cookie_options())
    return response


@marketplace.put("/farmers/me")
def create_farm_profile():
    user_id = session_user_id()
    if user_id is None:
        return jsonify(error="Log in to create a farm profile."), 401
    existing = db.session.get(Farm, user_id)
    if existing:
        return jsonify(farmer=farmer_json(existing))
    name = field(g.marketplace_body, "farmName", 100)
    if not name:
        return jsonify(error="Enter your farm name."), 400
    farm = Farm(user_id=user_id, name=name)
    db.session.add(farm)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        farm = db.session.get(Farm, user_id)
        if not farm:
            raise
    return jsonify(farmer=farmer_json(farm))


def listing_values(data, current_kind, current_unit):
    kind = data.get("kind", current_kind)
    if kind not in ("livestock", "produce"):
        return None
    allowed_units = ("animal",) if kind == "livestock" else PRODUCE_UNITS
    default_unit = current_unit if kind == current_kind else allowed_units[0]
    unit = data.get("unit", default_unit)
    if unit not in allowed_units:
        return None
    name = field(data, "name", 100)
    species = field(data, "species", 60)
    location = field(data, "location", 120)
    description = field(data, "description", 1000)
    price = field(data, "price", 10)
    quantity = field(data, "quantity", 6)
    email = field(data, "contactEmail", 250)
    phone = re.sub(r"[\s().-]", "", field(data, "contactPhone", 32))
    if not all((name, species, location, description)):
        return None
    if not re.fullmatch(r"(?:[0-9]{1,7}(?:\.[0-9]{1,2})?|\.[0-9]{1,2})", price) or Decimal(price) <= 0:
        return None
    if not re.fullmatch(r"[1-9][0-9]{0,5}", quantity):
        return None
    if data.get("contactEmail") and not EMAIL.fullmatch(email):
        return None
    if data.get("contactPhone") and not re.fullmatch(r"\+?[0-9]{7,15}", phone):
        return None
    if not email and not phone:
        return None
    return dict(name=name, kind=kind, unit=unit, species=species, location=location, description=description,
                price_cents=int(Decimal(price) * 100), quantity=int(quantity),
                contact_email=email, contact_phone=phone)


def read_listing_input(current_kind="livestock", current_unit="animal"):
    if request.mimetype != "multipart/form-data":
        return listing_values(g.marketplace_body, current_kind, current_unit), None, []
    kept_ids = request.form.getlist("keepPhotoId")
    uploads = request.files.getlist("photos")
    if len(kept_ids) + len(uploads) > MAX_LISTING_PHOTOS:
        raise ValueError("A listing can have up to 4 photos.")
    if any(not re.fullmatch(r"[1-9][0-9]{0,9}", value) for value in kept_ids):
        raise ValueError("One of the selected photos is invalid.")
    values = listing_values(request.form, current_kind, current_unit)
    photos = [ListingPhoto(data=encode_photo(upload)) for upload in uploads] if values else []
    return values, {int(value) for value in kept_ids}, photos


def encode_photo(upload):
    data = upload.stream.read(MAX_PHOTO_BYTES + 1)
    if len(data) > MAX_PHOTO_BYTES:
        raise ValueError("Each photo must be 5 MB or smaller.")
    output = BytesIO()
    try:
        with Image.open(BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width * image.height > 24_000_000:
                raise ValueError("Choose a photo with 24 megapixels or fewer.")
            photo = ImageOps.exif_transpose(image)
            photo.thumbnail((1440, 1440), Image.Resampling.LANCZOS)
            photo.convert("RGB").save(output, "JPEG", quality=86, optimize=True)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValueError("Choose a valid JPEG, PNG, or WebP image.") from None
    return output.getvalue()


INVALID_LISTING = ("Enter the listing details, a valid selling unit, a positive price with up to two decimal places, "
                   "a whole quantity, and a valid public email or phone number.")


@marketplace.get("/farms/<int(min=1,max=2147483647):farm_id>")
def public_farm_profile(farm_id):
    farm = db.session.get(Farm, farm_id)
    if farm is None:
        return jsonify(error="This farm could not be found."), 404

    listings = db.session.scalars(
        select(Listing)
        .where(Listing.farmer_id == farm.user_id, Listing.is_hidden.is_(False))
        .order_by(Listing.id.desc())
    )
    return jsonify(**farmer_json(farm), listings=[listing.as_dict() for listing in listings])


@marketplace.get("/listings")
def browse_listings():
    query = select(Listing).where(Listing.is_hidden.is_(False)).order_by(Listing.id.desc())
    limit = request.args.get("limit")
    if limit is not None:
        if not re.fullmatch(r"(?:[1-9]|[1-9][0-9]|100)", limit):
            return jsonify(error="Enter a listing limit between 1 and 100."), 400
        query = query.limit(int(limit))
    listings = db.session.scalars(query)
    return jsonify([listing.as_dict() for listing in listings])


@marketplace.get("/listings/<int:listing_id>")
def listing_detail(listing_id):
    listing = db.session.get(Listing, listing_id)
    if not listing or listing.is_hidden:
        return jsonify(error="This listing could not be found."), 404
    return jsonify(listing.as_dict())


@marketplace.get("/listings/<int:listing_id>/photos/<int:photo_id>")
def listing_photo(listing_id, photo_id):
    result = db.session.execute(
        select(ListingPhoto, Listing.is_hidden, Listing.farmer_id).join(Listing).where(
            ListingPhoto.id == photo_id, ListingPhoto.listing_id == listing_id,
        )
    ).one_or_none()
    if result is None:
        return jsonify(error="This photo could not be found."), 404
    photo, hidden, farmer_id = result
    if hidden and session_user_id() != farmer_id:
        return jsonify(error="This photo could not be found."), 404
    response = send_file(BytesIO(photo.data), mimetype="image/jpeg")
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@marketplace.get("/my-listings")
def own_listings():
    farm = current_farm()
    if not farm:
        return jsonify(error="Sign in as a farmer to manage listings."), 401
    listings = db.session.scalars(
        select(Listing).where(Listing.farmer_id == farm.user_id).order_by(Listing.id.desc())
    )
    return jsonify([
        dict(listing.as_dict(), hidden=True) if listing.is_hidden else listing.as_dict()
        for listing in listings
    ])


@marketplace.post("/listings")
def publish_listing():
    farm = current_farm()
    if not farm:
        return jsonify(error="Sign in as a farmer to manage listings."), 401
    try:
        values, kept_ids, photos = read_listing_input()
    except ValueError as error:
        return jsonify(error=str(error)), 400
    if not values:
        return jsonify(error=INVALID_LISTING), 400
    if kept_ids:
        return jsonify(error="A new listing cannot reuse existing photos."), 400
    listing = Listing(farm=farm, photos=photos, **values)
    db.session.add(listing)
    db.session.commit()
    return jsonify(listing.as_dict()), 201


@marketplace.patch("/listings/<int:listing_id>")
def edit_listing(listing_id):
    farm = current_farm()
    if not farm:
        return jsonify(error="Sign in as a farmer to manage listings."), 401
    owned_listing = (Listing.id == listing_id, Listing.farmer_id == farm.user_id)
    current = db.session.execute(select(Listing.kind, Listing.unit).where(*owned_listing)).one_or_none()
    if current is None:
        return jsonify(error="This listing could not be found."), 404
    try:
        values, kept_ids, photos = read_listing_input(*current)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    if not values:
        return jsonify(error=INVALID_LISTING), 400

    # Serialize edits before checking the current set of photos.
    result = db.session.execute(update(Listing).where(*owned_listing).values(**values))
    if not result.rowcount:
        db.session.rollback()
        return jsonify(error="This listing could not be found."), 404
    listing = db.session.get(Listing, listing_id)
    if kept_ids is not None:
        existing = {photo.id: photo for photo in listing.photos}
        if not kept_ids.issubset(existing):
            db.session.rollback()
            return jsonify(error="A photo has changed. Reload the listing and try again."), 409
        listing.photos = [photo for photo in listing.photos if photo.id in kept_ids] + photos
    db.session.commit()
    return jsonify(listing.as_dict())


@marketplace.delete("/listings/<int:listing_id>")
def remove_listing(listing_id):
    farm = current_farm()
    if not farm:
        return jsonify(error="Sign in as a farmer to manage listings."), 401
    result = db.session.execute(delete(Listing).where(Listing.id == listing_id, Listing.farmer_id == farm.user_id))
    if not result.rowcount:
        return jsonify(error="This listing could not be found."), 404
    db.session.execute(delete(ListingPhoto).where(ListingPhoto.listing_id == listing_id))
    db.session.commit()
    return "", 204
