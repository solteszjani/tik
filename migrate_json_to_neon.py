"""One-time import of the provided local JSON state into Neon PostgreSQL.
Usage: set DATABASE_URL and run python migrate_json_to_neon.py [path] [--replace]
By default refuses to overwrite an existing Neon state row.
"""
import json
import os
import sys

args = [a for a in sys.argv[1:] if a != "--replace"]
replace = "--replace" in sys.argv[1:]
url = os.environ.get("DATABASE_URL") or os.environ.get("NEON_DATABASE_URL")
if not url:
    raise SystemExit("Hiányzik a DATABASE_URL környezeti változó.")
source = args[0] if args else os.path.join(os.path.dirname(__file__), "data_import", "data.json")
if not os.path.isfile(source):
    raise SystemExit(f"Nem található az adatfájl: {source}")
with open(source, encoding="utf-8") as f:
    state = json.load(f)
if not isinstance(state, dict):
    raise SystemExit("A JSON gyökérértékének objektumnak kell lennie.")
try:
    import psycopg
    from psycopg.types.json import Jsonb
except ImportError as exc:
    raise SystemExit("Telepítsd: pip install 'psycopg[binary]'") from exc

with psycopg.connect(url, sslmode="require") as conn:
    conn.execute("CREATE TABLE IF NOT EXISTS brfk_tik_state (id SMALLINT PRIMARY KEY CHECK (id = 1), data JSONB NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())")
    existing = conn.execute("SELECT 1 FROM brfk_tik_state WHERE id=1").fetchone()
    if existing and not replace:
        raise SystemExit("A Neon adatbázisban már van állapot. Felülíráshoz add meg a --replace kapcsolót (előtte készíts mentést).")
    conn.execute("INSERT INTO brfk_tik_state (id,data,updated_at) VALUES (1,%s,NOW()) ON CONFLICT (id) DO UPDATE SET data=EXCLUDED.data, updated_at=NOW()", (Jsonb(state),))
print(f"Sikeres Neon import: {source}")
print("Beolvasott listák:", ", ".join(f"{k}={len(v)}" for k,v in state.items() if isinstance(v, list)))
