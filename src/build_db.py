"""Raw CSVs into one hourly SQLite table. The 15-minute prices that start on
2025-10-01 are averaged back to hourly, and UTC becomes market local time."""

import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
DB_PATH = ROOT / "data" / "prices.db"
SCHEMA_PATH = ROOT / "sql" / "schema.sql"

MARKET_TZ = "Europe/Zagreb"  # HR, HU and SI all trade on CET/CEST
YEARS = (2024, 2025)


def hourly_series(csv_path):
    s = pd.read_csv(csv_path, parse_dates=["utc"]).set_index("utc")["price_eur_mwh"]
    return s.sort_index().resample("1h").mean().dropna()


def to_market_time(s):
    """Relabel a UTC hourly series to local wall clock and cut it to YEARS."""
    local = s.tz_convert(MARKET_TZ)
    local = local[local.index.year.isin(YEARS)]
    df = pd.DataFrame(
        {
            "datetime": local.index.strftime("%Y-%m-%d %H:%M"),
            "price_eur_mwh": local.to_numpy().round(2),
        }
    )
    # the October fall-back hour repeats a label, keep the first so the key stays unique
    return df.drop_duplicates("datetime", keep="first")


def main():
    csv_paths = sorted(RAW_DIR.glob("*.csv"))
    if not csv_paths:
        raise SystemExit("no CSVs in data/raw - run src/fetch_prices.py first")

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as con:
        con.executescript(SCHEMA_PATH.read_text())

        for path in csv_paths:
            df = to_market_time(hourly_series(path))
            df.insert(0, "zone", path.stem)
            df.to_sql("da_prices", con, if_exists="append", index=False)
            print(f"{path.stem}: {len(df):>6} hours  {df['datetime'].iloc[0]} .. {df['datetime'].iloc[-1]}")

        con.execute("ANALYZE")
        total = con.execute("SELECT COUNT(*) FROM da_prices").fetchone()[0]
        print(f"{DB_PATH.relative_to(ROOT)}: {total} rows")


if __name__ == "__main__":
    main()
