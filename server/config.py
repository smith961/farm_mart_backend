import os
import secrets
from pathlib import Path
from dotenv import load_dotenv
from flask import Flask
from flask_bcrypt import Bcrypt
from flask_jwt_extended import JWTManager
from flask_migrate import Migrate
from flask_restful import Api
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import MetaData

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

app = Flask(__name__, static_folder=None)
app.config.update(
    SECRET_KEY=os.environ.get("FARM_MART_SECRET_KEY") or secrets.token_hex(32),
    SQLALCHEMY_DATABASE_URI=os.environ.get("FARM_MART_DATABASE_URL") or "sqlite:///farm-mart.sqlite",
    SESSION_COOKIE_SECURE=os.environ.get("FARM_MART_SECURE_COOKIES", "").lower() == "true",
    SESSION_COOKIE_SAMESITE="Strict",
    FRONTEND_BUILD_DIR=Path(__file__).resolve().parents[2] / "build",
)

metadata = MetaData(naming_convention={
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "ix": "ix_%(column_0_label)s",
})
db = SQLAlchemy(app, metadata=metadata)
migrate = Migrate(app, db)
bcrypt = Bcrypt(app)
api = Api(app)
jwt = JWTManager(app)
