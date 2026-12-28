import os, sqlite3
from dotenv import load_dotenv
from sqlalchemy import create_engine, MetaData, Boolean
load_dotenv(".env")
src = sqlite3.connect("server/instance/farm-mart.sqlite")
src.row_factory = sqlite3.Row
engine = create_engine(os.getenv("FARM_MART_DATABASE_URL"))
meta = MetaData()
meta.reflect(bind=engine)
order = ["users", "marketplace_farms", "marketplace_sessions", "marketplace_listings"]
with engine.begin() as conn:
    for name in order:
        rows = [dict(r) for r in src.execute(f'SELECT * FROM "{name}"')]
        table = meta.tables[name]
        for row in rows:
            data = {k: v for k, v in row.items() if k in table.columns}
            for k, v in data.items():
                if isinstance(table.columns[k].type, Boolean) and v is not None:
                    data[k] = bool(v)
            conn.execute(table.insert().values(**data))
        print(name, len(rows), "copied")
print("Done")