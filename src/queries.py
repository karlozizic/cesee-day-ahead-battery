import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "prices.db"
SQL_PATH = ROOT / "sql" / "queries.sql"


def load(path=SQL_PATH):
    """Split queries.sql into {name: statement} on its '-- name:' markers."""
    parts = re.split(r"^-- name:\s*(\w+)\s*$", path.read_text(), flags=re.M)
    return dict(zip(parts[1::2], (p.strip() for p in parts[2::2])))


def connect(path=DB_PATH):
    if not path.exists():
        raise SystemExit(f"{path} is missing - run src/fetch_prices.py and src/build_db.py first")
    return sqlite3.connect(path)
