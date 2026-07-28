"""Print the headline numbers, building the database first if it is not there yet."""

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

import build_db
import fetch_prices
import queries
from battery import daily_results, zone_year_summary

if not queries.DB_PATH.exists():
    fetch_prices.main([])
    build_db.main()

con = queries.connect()
sql = queries.load()
pd.set_option("display.width", 140)

for name in ("coverage", "spread_summary"):
    print(f"\n{name}")
    print(pd.read_sql_query(sql[name], con).to_string(index=False))

print("\nbattery value, EUR per MW per year")
prices = pd.read_sql_query(sql["prices_hourly"], con)
print(zone_year_summary(daily_results(prices)).to_string())
