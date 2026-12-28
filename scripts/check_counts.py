import sqlite3, glob
for f in glob.glob("server/instance/*.*"):
    con = sqlite3.connect(f)
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    print(f)
    for t in tables:
        print(" ", t, con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0])