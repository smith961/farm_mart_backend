import os
import unittest
from datetime import datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


class MarketplaceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        path = (Path(cls.temp.name) / "test.sqlite").as_posix()
        with patch.dict(os.environ, {"FARM_MART_DATABASE_URL": "sqlite:///" + path}):
            from app import app
            from config import db

        cls.app = app
        cls.db = db
        cls.app.config.update(TESTING=True, SESSION_COOKIE_SECURE=False)
        cls.addClassCleanup(cls.close_database)

    @classmethod
    def close_database(cls):
        with cls.app.app_context():
            cls.db.engine.dispose()

    def setUp(self):
        with self.app.app_context():
            self.db.drop_all()
            self.db.create_all()

    def register(self, client, email):
        response = client.post("/api/farmers", json={
            "farmName": "Hill Farm", "email": email, "password": "a farm password",
        })
        self.assertEqual(response.status_code, 201, response.get_json())
        self.assertIn("HttpOnly", response.headers["Set-Cookie"])
        return response.get_json()["farmer"]

    def test_farmer_publishes_and_guests_can_find_and_contact_them(self):
        owner, guest, other = (self.app.test_client() for _ in range(3))
        listing = {
            "name": "Alpine goats", "species": "Goats", "location": "Hill County",
            "description": "Three adult goats", "price": "125.50", "quantity": "3",
            "contactEmail": "sales+goats@example.com", "contactPhone": "+1 (555) 010-1234",
        }
        self.assertEqual(guest.get("/api/listings").get_json(), [])
        self.assertEqual(guest.post("/api/listings", json=listing).status_code, 401)
        owner_profile = self.register(owner, "owner@example.com")
        self.register(other, "other@example.com")
        self.assertEqual(owner.get("/api/session").get_json()["farmer"], owner_profile)

        for invalid in (dict(price="125.999"), dict(quantity="2.5"), dict(contactEmail="", contactPhone="")):
            self.assertEqual(owner.post("/api/listings", json={**listing, **invalid}).status_code, 400)

        response = owner.post("/api/listings", json=listing)
        self.assertEqual(response.status_code, 201, response.get_json())
        published = response.get_json()
        self.assertEqual(published, {
            "id": published["id"], "name": "Alpine goats", "species": "Goats",
            "kind": "livestock", "unit": "animal",
            "location": "Hill County", "description": "Three adult goats",
            "priceCents": 12550, "quantity": 3, "contactEmail": "sales+goats@example.com",
            "contactPhone": "+15550101234", "farmId": owner_profile["id"], "farmName": "Hill Farm",
        })
        self.close_database()
        self.assertEqual(guest.get("/api/listings").get_json(), [published])
        self.assertEqual(guest.get("/api/my-listings").status_code, 401)
        self.assertEqual(owner.get("/api/my-listings").get_json(), [published])
        self.assertEqual(other.get("/api/my-listings").get_json(), [])

        url = "/api/listings/" + str(published["id"])
        self.assertEqual(other.delete(url).status_code, 404)
        self.assertEqual(owner.delete(url).status_code, 204)
        self.assertEqual(guest.get("/api/listings").get_json(), [])
        self.assertEqual(owner.delete("/api/session").status_code, 204)
        self.assertEqual(owner.get("/api/session").get_json(), {"farmer": None, "signedIn": False})

    def test_public_farm_profile_only_shows_its_visible_listings(self):
        from models.marketplace import Listing

        owner, other, guest = (self.app.test_client() for _ in range(3))
        owner_profile = self.register(owner, "owner@example.com")
        other_profile = self.register(other, "other@example.com")
        path = f"/api/farms/{owner_profile['id']}"
        self.assertEqual(guest.get(path).get_json(), {**owner_profile, "listings": []})
        self.assertEqual(guest.get("/api/farms/999999").status_code, 404)
        self.assertEqual(guest.get("/api/farms/99999999999999999999").status_code, 404)

        details = {
            "name": "Alpine goats", "species": "Goats", "location": "Hill County",
            "description": "Goats for pickup.", "price": "125.50", "quantity": "3",
            "contactEmail": "sales@example.com",
        }
        visible = owner.post("/api/listings", json=details).get_json()
        hidden = owner.post("/api/listings", json={**details, "name": "Hidden goats"}).get_json()
        other_listing = other.post("/api/listings", json={**details, "name": "Other goats"}).get_json()
        with self.app.app_context():
            self.db.session.get(Listing, hidden["id"]).is_hidden = True
            self.db.session.commit()

        self.assertEqual(guest.get(path).get_json(), {**owner_profile, "listings": [visible]})
        other_path = f"/api/farms/{other_profile['id']}"
        self.assertEqual(guest.get(other_path).get_json(), {**other_profile, "listings": [other_listing]})
        self.assertEqual(owner.delete(f"/api/listings/{visible['id']}").status_code, 204)
        self.assertEqual(guest.get(path).get_json(), {**owner_profile, "listings": []})

    def test_existing_backend_user_can_switch_to_the_farmer_dashboard(self):
        from config import bcrypt
        from models.animal import User

        email, password = "legacy@example.com", "old-password"
        with self.app.app_context():
            now = datetime.utcnow()
            self.db.session.add(User(email=email, _password=bcrypt.generate_password_hash(password).decode(),
                                     created_at=now, updated_at=now))
            self.db.session.commit()

        farmer = self.app.test_client()
        self.assertEqual(farmer.post("/api/session", json={"email": email, "password": "incorrect"}).status_code, 401)
        response = farmer.post("/api/session", json={"email": email.upper(), "password": password})
        self.assertEqual(response.get_json(), {"farmer": None, "signedIn": True})
        self.assertEqual(farmer.get("/api/my-listings").status_code, 401)
        response = farmer.put("/api/farmers/me", json={"farmName": "Orchard Farm"})
        self.assertEqual(response.get_json()["farmer"]["farmName"], "Orchard Farm")
        self.assertEqual(farmer.get("/api/my-listings").get_json(), [])
        legacy = farmer.post("/login", json={"email": email, "password": password})
        self.assertEqual(legacy.status_code, 201, legacy.get_json())
        refresh = legacy.get_json()["refreshToken"]
        self.assertEqual(farmer.get("/get-access-token", headers={"Authorization": f"Bearer {refresh}"}).status_code, 201)

    def test_listing_photos_and_owner_edits_remain_consistent(self):
        from PIL import Image

        def photo():
            stream = BytesIO()
            Image.new("RGB", (1600, 800), "green").save(stream, format="PNG")
            stream.seek(0)
            return stream, "farm.png"

        owner, guest, other = (self.app.test_client() for _ in range(3))
        self.register(owner, "owner@example.com")
        self.register(other, "other@example.com")
        details = {
            "name": "Meadow cattle", "species": "Cattle", "location": "Meadow County",
            "description": "Two cattle for pickup.", "price": "250.50", "quantity": "2",
            "contactEmail": "sales@example.com",
        }
        invalid = owner.post("/api/listings", data={
            **details, "photos": (BytesIO(b"not a photo"), "invalid.png"),
        })
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(guest.get("/api/listings").get_json(), [])

        response = owner.post("/api/listings", data={**details, "photos": [photo(), photo()]})
        self.assertEqual(response.status_code, 201, response.get_json())
        listing = response.get_json()
        keep, remove = listing["photos"]
        path = f"/api/listings/{listing['id']}"
        self.assertEqual(guest.get(path).get_json(), listing)
        image_response = guest.get(keep["url"])
        self.assertEqual(image_response.mimetype, "image/jpeg")
        with Image.open(BytesIO(image_response.data)) as uploaded:
            self.assertEqual(uploaded.size, (1440, 720))

        self.assertEqual(guest.patch(path, json=details).status_code, 401)
        self.assertEqual(other.patch(path, json=details).status_code, 404)
        stale = owner.patch(path, data={
            **details, "price": "5.00", "keepPhotoId": 999, "photos": photo(),
        })
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(guest.get(path).get_json(), listing)

        edited = owner.patch(path, data={
            **details, "price": "275.25", "quantity": "4", "keepPhotoId": keep["id"], "photos": photo(),
        }).get_json()
        self.assertEqual(edited["priceCents"], 27525)
        self.assertEqual(edited["quantity"], 4)
        self.assertEqual(len(edited["photos"]), 2)
        self.assertEqual(edited["photos"][0], keep)
        self.assertEqual(guest.get(remove["url"]).status_code, 404)
        self.assertEqual(guest.get(edited["photos"][1]["url"]).status_code, 200)

        latest = owner.post("/api/listings", json={**details, "name": "New listing"}).get_json()
        self.assertEqual(guest.get("/api/listings?limit=1").get_json(), [latest])
        self.assertEqual(owner.delete(path).status_code, 204)
        self.assertEqual(guest.get(path).status_code, 404)
        self.assertEqual(guest.get(keep["url"]).status_code, 404)

    def test_schema_setup_supports_the_older_users_table(self):
        from sqlalchemy import inspect, text
        from app import init_db

        with self.app.app_context():
            self.db.drop_all()
            with self.db.engine.begin() as connection:
                connection.execute(text(
                    "CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR(250) NOT NULL UNIQUE, "
                    "created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"
                ))
                connection.execute(text(
                    "INSERT INTO users (id, email, created_at, updated_at) "
                    "VALUES (1, 'older@example.com', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ))
            init_db()
            init_db()
            self.assertIn("_password", {column["name"] for column in inspect(self.db.engine).get_columns("users")})
            self.assertEqual(self.db.session.execute(text("SELECT COUNT(*) FROM users")).scalar_one(), 1)

        farmer = self.app.test_client()
        self.assertEqual(farmer.post("/api/session", json={
            "email": "older@example.com", "password": "an unknown password",
        }).status_code, 401)
        self.register(farmer, "new@example.com")

    def test_upgrade_preserves_livestock_and_supports_produce_units(self):
        from sqlalchemy import text
        from app import init_db

        seller, buyer = self.app.test_client(), self.app.test_client()
        self.register(seller, "produce@example.com")
        livestock = {
            "name": "Alpine goats", "species": "Goats", "location": "Hill County",
            "description": "Goats ready for pickup.", "price": "120.00", "quantity": "4",
            "contactEmail": "farm@example.com",
        }
        old_listing = seller.post("/api/listings", json=livestock).get_json()
        old_path = f"/api/listings/{old_listing['id']}"

        with self.app.app_context():
            with self.db.engine.begin() as connection:
                connection.execute(text("ALTER TABLE marketplace_listings DROP COLUMN kind"))
                connection.execute(text("ALTER TABLE marketplace_listings DROP COLUMN unit"))
                connection.execute(text("ALTER TABLE marketplace_listings DROP COLUMN is_hidden"))
            init_db()
            init_db()
        self.assertEqual(buyer.get(old_path).get_json(), old_listing)

        produce = {
            **livestock, "name": "Cherry tomatoes", "species": "Tomatoes",
            "description": "Ripe tomatoes picked this morning.", "kind": "produce", "unit": "crate",
        }
        for kind, unit in (("produce", "animal"), ("livestock", "crate"), ("unknown", "crate")):
            self.assertEqual(seller.post("/api/listings", json={**produce, "kind": kind, "unit": unit}).status_code, 400)
        response = seller.post("/api/listings", data=produce, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 201, response.get_json())
        listing = response.get_json()
        self.assertEqual((listing["kind"], listing["species"], listing["unit"]), ("produce", "Tomatoes", "crate"))

        produce_path = f"/api/listings/{listing['id']}"
        changes = {key: value for key, value in produce.items() if key not in ("kind", "unit")}
        updated = seller.patch(produce_path, json={**changes, "price": "22.50"}).get_json()
        self.assertEqual((updated["kind"], updated["unit"], updated["priceCents"]), ("produce", "crate", 2250))
        self.assertEqual(buyer.get(produce_path).get_json(), updated)

    def test_super_admin_access_and_listing_moderation(self):
        owner, operator, guest = (self.app.test_client() for _ in range(3))
        self.register(owner, "farmer@example.com")
        self.register(operator, "admin@example.com")
        details = {
            "name": "Alpine goats", "species": "Goats", "location": "Hill County",
            "description": "Goats ready for pickup.", "price": "120.00", "quantity": "4",
            "contactEmail": "farm@example.com",
        }
        from PIL import Image

        photo = BytesIO()
        Image.new("RGB", (2, 2)).save(photo, format="PNG")
        photo.seek(0)
        published = owner.post("/api/listings", data={**details, "photos": (photo, "goats.png")})
        self.assertEqual(published.status_code, 201)
        listing = published.get_json()
        public_path = f"/api/listings/{listing['id']}"
        admin_path = f"/api/admin/listings/{listing['id']}"
        dashboard = "/api/admin/dashboard"
        photo_url = listing["photos"][0]["url"]

        self.assertEqual(guest.get(dashboard).status_code, 401)
        self.assertEqual(guest.patch(admin_path, json={"hidden": True}).status_code, 401)
        self.assertEqual(operator.get(dashboard).status_code, 403)
        self.assertEqual(owner.patch(admin_path, json={"hidden": True}).status_code, 403)
        runner = self.app.test_cli_runner()
        for email in ("ADMIN@EXAMPLE.COM", "admin@example.com"):
            result = runner.invoke(args=["super-admin", email])
            self.assertEqual(result.exit_code, 0, result.output)

        response = operator.get(dashboard)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.get_json()["counts"], {"accounts": 2, "farms": 2, "published": 1, "hidden": 0})
        accounts = operator.get(dashboard, query_string={"section": "accounts"}).get_json()["rows"]
        self.assertEqual(accounts[0]["email"], "admin@example.com")
        self.assertTrue(accounts[0]["superAdmin"])
        self.assertFalse(accounts[1]["superAdmin"])
        self.assertNotIn("_password", accounts[0])
        self.assertEqual(operator.get(dashboard, query_string={"page": 2}).get_json()["rows"], [])
        self.assertEqual(operator.get(dashboard, query_string={"page": 0}).status_code, 400)
        self.assertEqual(operator.patch(admin_path, json={"hidden": "true"}).status_code, 400)

        self.assertEqual(operator.patch(admin_path, json={"hidden": True}).status_code, 204)
        self.assertEqual(guest.get("/api/listings?limit=1").get_json(), [])
        self.assertEqual(guest.get(public_path).status_code, 404)
        self.assertEqual(guest.get(photo_url).status_code, 404)
        self.assertEqual(owner.get(photo_url).status_code, 200)
        self.assertTrue(owner.get("/api/my-listings").get_json()[0]["hidden"])
        self.assertEqual(owner.patch(public_path, json={**details, "hidden": False}).status_code, 200)
        self.assertEqual(guest.get(public_path).status_code, 404)
        self.assertEqual(operator.get(dashboard).get_json()["counts"]["hidden"], 1)
        self.assertEqual(operator.patch(admin_path, json={"hidden": False}).status_code, 204)
        self.assertEqual(guest.get(public_path).get_json(), listing)
        self.assertEqual(guest.get(photo_url).status_code, 200)

        result = runner.invoke(args=["super-admin", "--revoke", "admin@example.com"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(operator.get(dashboard).status_code, 403)
        self.assertEqual(operator.patch(admin_path, json={"hidden": True}).status_code, 403)
