"""Daily arbitrage model for a 1 MW / 2 MWh battery."""

import numpy as np
import pandas as pd
from scipy.optimize import linprog

POWER_MW = 1.0
ENERGY_MWH = 2.0
ROUND_TRIP = 0.90
ETA = np.sqrt(ROUND_TRIP)  # loss split evenly over charge and discharge


def day_plan(day_prices):
    """Net grid draw per hour: positive charging, negative discharging."""
    h = len(day_prices)
    tri = np.tril(np.ones((h, h)))
    soc = np.hstack([ETA * tri, -tri / ETA])  # soc after each hour, per MW of each
    A_ub = np.vstack([
        soc,                                         # soc_t <= usable capacity
        -soc,                                        # soc_t >= 0
        np.hstack([np.zeros(h), np.ones(h) / ETA]),  # one cycle of throughput a day
    ])
    b_ub = np.concatenate([np.full(h, ENERGY_MWH), np.zeros(h), [ENERGY_MWH]])
    res = linprog(
        c=np.concatenate([day_prices, -day_prices]),  # purchase cost minus sales revenue
        A_ub=A_ub,
        b_ub=b_ub,
        A_eq=soc[[-1]],                               # closing balance of the day
        b_eq=[0.0],
        bounds=(0, POWER_MW),
    )
    if not res.success:
        raise RuntimeError(f"LP failed: {res.message}")
    return res.x[:h] - res.x[h:]


def revenue(day_prices, plan):
    """What `plan` earns against `day_prices`."""
    n = min(len(day_prices), len(plan))
    return -float(day_prices[:n] @ plan[:n])


def daily_results(prices):
    """Both strategies per zone and day. `prices` is long: zone, day, hour, price."""
    prices = prices.sort_values(["zone", "day", "hour"])
    records = []

    for zone, zone_prices in prices.groupby("zone"):
        by_day = {day: g["price_eur_mwh"].to_numpy() for day, g in zone_prices.groupby("day")}
        plans = {day: day_plan(p) for day, p in by_day.items()}
        days = sorted(by_day)

        for i, day in enumerate(days):
            p = by_day[day]
            # naive case: yesterday's schedule against today's prices. Feasible
            # either way, the limits do not depend on price
            previous = plans[days[i - 1]] if i else None
            records.append({
                "zone": zone,
                "day": day,
                "year": int(day[:4]),
                "month": day[:7],
                "hours": len(p),
                "price_mean": p.mean(),
                "price_min": p.min(),
                "price_max": p.max(),
                "price_range": p.max() - p.min(),
                "mwh_discharged": -plans[day].clip(max=0).sum(),
                "revenue_perfect": revenue(p, plans[day]),
                "revenue_naive": np.nan if previous is None else revenue(p, previous),
            })

    out = pd.DataFrame(records)
    out["uncertainty_cost"] = out["revenue_perfect"] - out["revenue_naive"]
    return out


def zone_year_summary(daily):
    """Aggregate per zone and year, dropping days the naive case cannot cover."""
    comparable = daily.dropna(subset=["revenue_naive"])
    out = comparable.groupby(["zone", "year"]).agg(
        days=("day", "count"),
        naive_loss_days=("revenue_naive", lambda s: (s < 0).sum()),
        mean_daily_range=("price_range", "mean"),
        mwh_discharged=("mwh_discharged", "sum"),
        perfect=("revenue_perfect", "sum"),
        naive=("revenue_naive", "sum"),
    )
    out["uncertainty_cost"] = out["perfect"] - out["naive"]
    out["capture_rate_pct"] = 100 * out["naive"] / out["perfect"]
    out["eur_per_mwh_cycled"] = out["perfect"] / out["mwh_discharged"]
    return out.round(1)
