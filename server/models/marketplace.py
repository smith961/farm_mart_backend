from flask import url_for
from sqlalchemy import false

from config import db


class Farm(db.Model):
    __tablename__ = "marketplace_farms"

    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    name = db.Column(db.String(100), nullable=False)


class SuperAdmin(db.Model):
    __tablename__ = "marketplace_super_admins"

    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)


class MarketplaceSession(db.Model):
    __tablename__ = "marketplace_sessions"

    token_hash = db.Column(db.String(64), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    expires_at = db.Column(db.BigInteger, nullable=False, index=True)


class Listing(db.Model):
    __tablename__ = "marketplace_listings"
    __table_args__ = (
        db.CheckConstraint("price_cents > 0"),
        db.CheckConstraint("quantity > 0"),
        {"sqlite_autoincrement": True},
    )

    id = db.Column(db.Integer, primary_key=True)
    farmer_id = db.Column(
        db.Integer, db.ForeignKey("marketplace_farms.user_id", ondelete="CASCADE"),
        index=True, nullable=False,
    )
    name = db.Column(db.String(100), nullable=False)
    kind = db.Column(db.String(12), nullable=False, server_default="livestock")
    unit = db.Column(db.String(12), nullable=False, server_default="animal")
    is_hidden = db.Column(db.Boolean, nullable=False, server_default=false())
    species = db.Column(db.String(60), nullable=False)
    location = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, nullable=False)
    price_cents = db.Column(db.Integer, nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    contact_email = db.Column(db.String(254), nullable=False)
    contact_phone = db.Column(db.String(16), nullable=False)

    farm = db.relationship(Farm, lazy="joined")
    photos = db.relationship("ListingPhoto", lazy="selectin", order_by="ListingPhoto.id",
                             cascade="all, delete-orphan")

    def as_dict(self):
        listing = {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "unit": self.unit,
            "species": self.species,
            "location": self.location,
            "description": self.description,
            "priceCents": self.price_cents,
            "quantity": self.quantity,
            "contactEmail": self.contact_email,
            "contactPhone": self.contact_phone,
            "farmId": self.farmer_id,
            "farmName": self.farm.name,
        }
        if self.photos:
            listing["photos"] = [{
                "id": photo.id,
                "url": url_for("marketplace.listing_photo", listing_id=self.id, photo_id=photo.id),
            } for photo in self.photos]
        return listing


class ListingPhoto(db.Model):
    __tablename__ = "marketplace_listing_photos"
    __table_args__ = {"sqlite_autoincrement": True}

    id = db.Column(db.Integer, primary_key=True)
    listing_id = db.Column(db.Integer, db.ForeignKey("marketplace_listings.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    data = db.deferred(db.Column(db.LargeBinary, nullable=False))
