import os
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
load_dotenv(".env")
engine = create_engine(os.getenv("FARM_MART_DATABASE_URL"))
with engine.begin() as conn:
    cols = conn.execute(text("""
        SELECT table_name, column_name, column_default
        FROM information_schema.columns
        WHERE table_schema='public' AND column_default LIKE 'nextval%'
    """)).fetchall()
    for table, column, default in cols:
        seq = default.split("'")[1]
        conn.execute(text(f'SELECT setval(\'{seq}\', COALESCE((SELECT MAX("{column}") FROM "{table}"), 1))'))
        print(table, column, "fixed")
print("Done")