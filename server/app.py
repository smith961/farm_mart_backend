import os

from flask import request, send_from_directory
from sqlalchemy import inspect, text

from config import app, db
from controllers.admin import admin, super_admin_command
from controllers.marketplace import MAX_LISTING_REQUEST_BYTES, marketplace

app.config["MAX_CONTENT_LENGTH"] = MAX_LISTING_REQUEST_BYTES
app.register_blueprint(marketplace)
app.register_blueprint(admin)
app.cli.add_command(super_admin_command)


@app.get("/store")
@app.get("/dashboard")
@app.get("/admin")
@app.get("/login")
@app.get("/signup")
@app.get("/aboutus")
@app.get("/contactus")
def frontend():
    return send_from_directory(app.config["FRONTEND_BUILD_DIR"], "index.html")


@app.get("/farms/<int(min=1,max=2147483647):farm_id>")
def farm_frontend(farm_id):
    return frontend()


@app.get("/store/<int:listing_id>")
def listing_frontend(listing_id):
    return frontend()


@app.get("/static/<path:filename>")
@app.get("/images/<path:filename>")
def frontend_asset(filename):
    directory = request.path.split("/", 2)[1]
    return send_from_directory(app.config["FRONTEND_BUILD_DIR"] / directory, filename)


def init_db():
    """Create any missing tables in the configured database."""
    with db.engine.begin() as connection:
        schema = inspect(connection)
        if schema.has_table("users") and "_password" not in {column["name"] for column in schema.get_columns("users")}:
            connection.execute(text("ALTER TABLE users ADD COLUMN _password VARCHAR(250)"))
        if schema.has_table("marketplace_listings"):
            columns = {column["name"] for column in schema.get_columns("marketplace_listings")}
            if "kind" not in columns:
                connection.execute(text(
                    "ALTER TABLE marketplace_listings ADD COLUMN kind VARCHAR(12) NOT NULL DEFAULT 'livestock'"
                ))
            if "unit" not in columns:
                connection.execute(text(
                    "ALTER TABLE marketplace_listings ADD COLUMN unit VARCHAR(12) NOT NULL DEFAULT 'animal'"
                ))
            if "is_hidden" not in columns:
                connection.execute(text(
                    "ALTER TABLE marketplace_listings ADD COLUMN is_hidden BOOLEAN NOT NULL DEFAULT FALSE"
                ))
    db.create_all()


@app.cli.command("init-db")
def init_db_command():
    """Set up the Farm Mart database."""
    init_db()


if __name__ == "__main__":
    with app.app_context():
        init_db()
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "4000")))
