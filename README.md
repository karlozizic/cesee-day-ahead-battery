# Battery arbitrage on the HR, HU and SI day-ahead markets

Day-ahead prices for Croatia, Hungary and Slovenia in 2024-2025, and what a
1 MW / 2 MWh battery would have earned in each zone with and without knowing
tomorrow's prices.

| Zone | Perfect foresight | Yesterday's prices | Cost of uncertainty |
| --- | --- | --- | --- |
| HU | 112.3 / 99.9 | 99.2 / 88.0 | 13.2 / 11.9 |
| HR | 89.5 / 89.0 | 77.6 / 78.0 | 11.9 / 11.0 |
| SI | 82.6 / 86.1 | 70.5 / 74.5 | 12.1 / 11.6 |

Thousands of EUR per MW per year, 2024 / 2025.

Hungary wins both years, and not because power is dearer there. The cycle limit
binds every day in every zone, so it comes down to the shape of the day: HU paid 162
EUR per MWh cycled in 2024 where HR paid 129. Not knowing tomorrow's prices costs
11-13 kEUR/MW/year, 12-15% of the maximum, much the same everywhere.

Spreads between the zones are systematic. HU settled 6.12 EUR/MWh above HR and 9.53
above SI on average in 2024, and HR and SI cleared within half a euro of each other
in 43-49% of hours against 25-28% on the two Hungarian borders.

Serbia was meant to be the fourth zone, but the free source has no Serbian prices
for January to September 2025.

## Running it

```
python -m venv .venv && .venv/Scripts/activate
pip install -r requirements.txt
python demo.py
```

`demo.py` downloads the prices, builds `data/prices.db` and prints the tables above,
about a minute. The notebook adds the charts and the Excel export behind
`docs/powerbi_spec.md`, `pytest -q` runs the tests, and the queries work on their own
with `sqlite3 -header -column data/prices.db < sql/queries.sql`.

## Notes

Prices come from the [energy-charts](https://api.energy-charts.info/) API. HU and SI
are CC BY 4.0 through SMARD, HR is marked internal use only, so `data/` and
`outputs/` stay out of the repo.

The auction moved to 15-minute products on 1 October 2025 and I average those back
to hourly. The October clock change repeats a wall-clock hour and only the first one
is kept, so each zone has 8 783 hours in 2024 and 8 759 in 2025.

One cycle a day, 90% round trip, every day starts and ends empty. Prices are taken
as given: no bid-ask, no imbalance, no degradation and no ancillary services, which
in reality are a large part of what a battery earns.
