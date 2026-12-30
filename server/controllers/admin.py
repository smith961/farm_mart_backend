import click
from flask import Blueprint, jsonify, request
from flask.cli import with_appcontext
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from config import db
from controllers.marketplace import prevent_caching, session_user_id
from models.animal import User
from models.marketplace import Farm, Listing, SuperAdmin


admin = Blueprint("marketplace_admin", __name__, url_prefix="/api/admin")
PAGE_SIZE = 25
admin.after_request(prevent_caching)


@admin.before_request
def require_super_admin():
    user_id = session_user_id()
    if user_id is None:
        return jsonify(error="Sign in to open the super admin dashboard."), 401
    if db.session.get(SuperAdmin, user_id) is None:
        return jsonify(error="This account does not have super admin access."), 403
    return None


@admin.get("/dashboard")
def dashboard():
    section = request.args.get("section", "listings")
    page = request.args.get("page", "1")
    if section not in {"listings", "accounts"} or not page.isascii() or not page.isdecimal() or len(page) > 7:
        return jsonify(error="Choose a valid dashboard section and page."), 400
    page = int(page)
    if page < 1:
        return jsonify(error="Choose a valid dashboard page."), 400

    listing_counts = dict(db.session.execute(
        select(Listing.is_hidden, func.count()).group_by(Listing.is_hidden)
    ).tuples().all())
    counts = {
        "accounts": db.session.scalar(select(func.count()).select_from(User)),
        "farms": db.session.scalar(select(func.count()).select_from(Farm)),
        "published": listing_counts.get(False, 0),
        "hidden": listing_counts.get(True, 0),
    }
    if section == "accounts":
        query = (
            select(User.id, User.email, Farm.name.label("farmName"), SuperAdmin.user_id.is_not(None).label("superAdmin"))
            .outerjoin(Farm, Farm.user_id == User.id)
            .outerjoin(SuperAdmin, SuperAdmin.user_id == User.id)
            .order_by(User.id.desc())
        )
        total = counts["accounts"]
    else:
        query = (
            select(Listing.id, Listing.name, Listing.kind, Listing.location, Listing.is_hidden.label("hidden"),
                   Farm.name.label("farmName"))
            .outerjoin(Farm, Farm.user_id == Listing.farmer_id)
            .order_by(Listing.id.desc())
        )
        total = counts["published"] + counts["hidden"]

    rows = db.session.execute(query.offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)).mappings()
    return jsonify(counts=counts, rows=[dict(row) for row in rows], total=total, pageSize=PAGE_SIZE)


@admin.patch("/listings/<int:listing_id>")
def set_listing_visibility(listing_id):
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("hidden"), bool):
        return jsonify(error="Choose whether to hide or restore the listing."), 400
    result = db.session.execute(
        update(Listing).where(Listing.id == listing_id).values(is_hidden=body["hidden"])
    )
    if not result.rowcount:
        db.session.rollback()
        return jsonify(error="This listing could not be found."), 404
    db.session.commit()
    return "", 204


@click.command("super-admin")
@click.argument("email")
@click.option("--revoke", is_flag=True, help="Remove super admin access.")
@with_appcontext
def super_admin_command(email, revoke):
    """Grant or revoke super admin access for an existing account."""
    users = db.session.scalars(
        select(User).where(func.lower(User.email) == email.strip().lower()).limit(2)
    ).all()
    if len(users) != 1:
        raise click.ClickException("Enter the email of one existing account.")
    user = users[0]
    if revoke:
        db.session.execute(delete(SuperAdmin).where(SuperAdmin.user_id == user.id))
        db.session.commit()
        click.echo("Super admin access revoked.")
        return
    if not user._password:
        raise click.ClickException("This account needs a password before it can sign in.")
    if db.session.get(SuperAdmin, user.id) is None:
        db.session.add(SuperAdmin(user_id=user.id))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            if db.session.get(SuperAdmin, user.id) is None:
                raise
    click.echo("Super admin access granted.")
