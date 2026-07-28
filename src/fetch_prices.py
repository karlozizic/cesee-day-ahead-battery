"""Download day-ahead prices per zone into data/raw/. Timestamps stay in UTC."""

import argparse
import time
from pathlib import Path

import pandas as pd
import requests

API = "https://api.energy-charts.info/price"
ZONES = ["HR", "HU", "SI"]
RAW_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"


def fetch_zone(zone, start, end, attempts=5):
    """Get one zone, backing off when the API throttles."""
    for i in range(attempts):
        r = requests.get(API, params={"bzn": zone, "start": start, "end": end}, timeout=180)
        if r.status_code == 429:
            time.sleep(15 * (i + 1))
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError(f"{zone}: still rate-limited after {attempts} attempts")


def to_frame(payload):
    df = pd.DataFrame(
        {
            "utc": pd.to_datetime(payload["unix_seconds"], unit="s", utc=True),
            "price_eur_mwh": payload["price"],
        }
    )
    return df.dropna(subset=["price_eur_mwh"])  # not every zone has a complete series


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--start", default="2024-01-01")
    ap.add_argument("--end", default="2025-12-31", help="last day to request, inclusive")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    for zone in ZONES:
        out = RAW_DIR / f"{zone}.csv"
        if out.exists() and not args.force:
            print(f"{zone}: {out.name} already present, skipping")
            continue

        df = to_frame(fetch_zone(zone, args.start, args.end))
        df.to_csv(out, index=False)
        print(f"{zone}: {len(df):>6} points  {df['utc'].min()} .. {df['utc'].max()}")
        time.sleep(5)


if __name__ == "__main__":
    main()
