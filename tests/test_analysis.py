import calendar

import build_db
import numpy as np
import pandas as pd
import pytest
import queries
from scipy.optimize import linprog

from battery import (
    ENERGY_MWH,
    ETA,
    POWER_MW,
    ROUND_TRIP,
    daily_results,
    day_plan,
    revenue,
    zone_year_summary,
)

GRID_MWH = ENERGY_MWH / ETA      # bought from the grid to fill the battery, 2.108 MWh
DELIVERED_MWH = ENERGY_MWH * ETA  # sold back to the grid, 1.897 MWh


def soc_path(plan):
    """State of charge after each hour, reconstructed from the net grid draw."""
    return np.cumsum(ETA * plan.clip(min=0) + plan.clip(max=0) / ETA)


def take(prices, energy):
    """Value of taking `energy` MWh from the front of `prices` at up to 1 MW an hour."""
    return float(prices @ np.clip(energy - np.arange(len(prices)), 0, POWER_MW))


def unordered_bound(prices):
    """Buy the cheapest hours, sell the dearest, ignore chronology: an upper bound."""
    ordered = np.sort(prices)
    return take(ordered[::-1], DELIVERED_MWH) - take(ordered, GRID_MWH)


def volatile_day(seed, hours=24):
    return np.random.default_rng(seed).normal(90, 60, hours)


def cheap_then_dear():
    """A day whose cheap hours all come before its expensive ones."""
    prices = np.full(24, 100.0)
    prices[[0, 1, 2]] = 10.0  # three cheap hours, so the 1 MW charge limit is not binding
    prices[[18, 19]] = 200.0
    return prices


def hourly_frame(days, zone="TT"):
    return pd.DataFrame([
        {"zone": zone, "day": day, "hour": hour, "price_eur_mwh": price}
        for day, prices in days.items()
        for hour, price in enumerate(prices)
    ])


@pytest.fixture(scope="module")
def con():
    if not queries.DB_PATH.exists():
        pytest.skip("no database - run src/fetch_prices.py and src/build_db.py first")
    connection = queries.connect()
    yield connection
    connection.close()


@pytest.fixture(scope="module")
def statements():
    return queries.load()


@pytest.fixture(scope="module")
def prices(con, statements):
    return pd.read_sql_query(statements["prices_hourly"], con)


# --- the linear program ------------------------------------------------------

def test_flat_prices_leave_the_battery_idle():
    # a cycle always loses 10%, so with no spread to work with the optimum is to sit
    assert day_plan(np.full(24, 80.0)) == pytest.approx(np.zeros(24), abs=1e-6)


def test_hand_computed_optimum():
    # fill the battery from the three cheap hours, empty it into the two dear ones
    expected = DELIVERED_MWH * 200 - GRID_MWH * 10
    assert revenue(cheap_then_dear(), day_plan(cheap_then_dear())) == pytest.approx(expected)


def test_optimum_reaches_the_bound_when_the_cheap_hours_come_first():
    prices = cheap_then_dear()
    assert revenue(prices, day_plan(prices)) == pytest.approx(unordered_bound(prices))


def test_chronology_costs_money_when_the_day_is_reversed():
    prices = cheap_then_dear()[::-1].copy()  # dear hours first, so charging comes too late
    assert revenue(prices, day_plan(prices)) < unordered_bound(prices) - 1.0


@pytest.mark.parametrize("seed", range(12))
def test_never_beats_the_chronology_free_bound(seed):
    prices = volatile_day(seed)
    earned = revenue(prices, day_plan(prices))
    assert 0 <= earned <= unordered_bound(prices) + 1e-6


@pytest.mark.parametrize("seed", range(12))
def test_power_and_energy_limits_hold(seed):
    plan = day_plan(volatile_day(seed))
    soc = soc_path(plan)
    assert np.abs(plan).max() <= POWER_MW + 1e-9
    assert soc.min() >= -1e-9
    assert soc.max() <= ENERGY_MWH + 1e-9
    assert soc[-1] == pytest.approx(0, abs=1e-9)          # empty again at midnight
    assert -plan.clip(max=0).sum() <= DELIVERED_MWH + 1e-9  # at most one cycle


def explicit_lp(prices):
    """The same model with an explicit soc variable per hour.

    Nothing shared with day_plan but the solver, so matching objectives check the
    constraint matrix.
    """
    h = len(prices)
    charge, discharge, soc = slice(0, h), slice(h, 2 * h), slice(2 * h, 3 * h)

    balance = np.zeros((h, 3 * h))  # soc_t - soc_(t-1) - eta*charge_t + discharge_t/eta = 0
    for t in range(h):
        balance[t, soc.start + t] = 1.0
        balance[t, charge.start + t] = -ETA
        balance[t, discharge.start + t] = 1 / ETA
        if t:
            balance[t, soc.start + t - 1] = -1.0
    empty_at_midnight = np.zeros((1, 3 * h))
    empty_at_midnight[0, soc.stop - 1] = 1.0
    one_cycle = np.zeros((1, 3 * h))
    one_cycle[0, discharge] = 1 / ETA

    objective = np.zeros(3 * h)
    objective[charge], objective[discharge] = prices, -prices
    result = linprog(
        objective,
        A_ub=one_cycle,
        b_ub=[ENERGY_MWH],
        A_eq=np.vstack([balance, empty_at_midnight]),
        b_eq=np.append(np.zeros(h), 0.0),
        bounds=[(0, POWER_MW)] * 2 * h + [(0, ENERGY_MWH)] * h,
    )
    assert result.success
    return -result.fun


@pytest.mark.parametrize("seed", range(8))
def test_matches_an_independently_written_formulation(seed):
    prices = volatile_day(seed)
    assert revenue(prices, day_plan(prices)) == pytest.approx(explicit_lp(prices), abs=1e-6)


def test_round_trip_loss_is_ninety_percent():
    plan = day_plan(volatile_day(2))
    assert -plan.clip(max=0).sum() / plan.clip(min=0).sum() == pytest.approx(ROUND_TRIP)


def test_a_full_cycle_moves_the_expected_energy():
    plan = day_plan(cheap_then_dear())
    assert plan.clip(min=0).sum() == pytest.approx(GRID_MWH)
    assert -plan.clip(max=0).sum() == pytest.approx(DELIVERED_MWH)


def test_revenue_scales_with_the_price_level():
    prices = volatile_day(4)
    assert revenue(2 * prices, day_plan(2 * prices)) == pytest.approx(
        2 * revenue(prices, day_plan(prices))
    )


def test_a_uniform_price_shift_only_costs_the_losses():
    prices, shift = cheap_then_dear(), 25.0
    # buys 2.108 MWh and sells 1.897, so lifting the whole curve costs the difference
    expected = revenue(prices, day_plan(prices)) - shift * (GRID_MWH - DELIVERED_MWH)
    shifted = prices + shift
    assert revenue(shifted, day_plan(shifted)) == pytest.approx(expected)


def test_flat_negative_prices_are_worth_cycling():
    # being paid to consume: the 10% round-trip loss becomes income
    prices = np.full(24, -10.0)
    assert revenue(prices, day_plan(prices)) == pytest.approx(10 * (GRID_MWH - DELIVERED_MWH))


def test_charges_into_a_negative_price():
    prices = np.full(24, 100.0)
    prices[4] = -50.0
    assert day_plan(prices)[4] == pytest.approx(POWER_MW)


def test_clock_change_day_lengths():
    for hours in (23, 24, 25):
        plan = day_plan(volatile_day(3, hours))
        assert len(plan) == hours
        assert soc_path(plan)[-1] == pytest.approx(0, abs=1e-9)


# --- the two strategies ------------------------------------------------------

def test_naive_strategy_dispatches_yesterdays_schedule():
    today = cheap_then_dear()
    mirrored = today[::-1].copy()  # same day upside down, so the schedule is wrong
    daily = daily_results(hourly_frame({"2024-01-01": today, "2024-01-02": mirrored}))

    assert np.isnan(daily.loc[0, "revenue_naive"])  # nothing to copy on the first day
    assert daily.loc[1, "revenue_perfect"] > 0
    assert daily.loc[1, "revenue_naive"] < 0  # charged through the peak, sold into the trough
    assert daily.loc[1, "uncertainty_cost"] > daily.loc[1, "revenue_perfect"]


def test_naive_equals_perfect_when_the_day_repeats():
    prices = cheap_then_dear()
    daily = daily_results(hourly_frame({f"2024-01-0{d}": prices for d in (1, 2, 3)}))
    assert daily["revenue_naive"].to_numpy()[1:] == pytest.approx(
        daily["revenue_perfect"].to_numpy()[1:]
    )


def test_yesterdays_schedule_is_truncated_on_a_shorter_day():
    long_day = np.append(cheap_then_dear(), 150.0)  # 25 hours, as in October
    next_day = volatile_day(7)
    daily = daily_results(hourly_frame({"2024-10-27": long_day, "2024-10-28": next_day}))

    expected = -(next_day @ day_plan(long_day)[:24])
    assert daily.loc[1, "revenue_naive"] == pytest.approx(expected)


def test_zones_are_solved_independently():
    frames = [
        hourly_frame({"2024-01-01": cheap_then_dear(), "2024-01-02": volatile_day(8)}, zone="AA"),
        hourly_frame({"2024-01-01": volatile_day(9), "2024-01-02": volatile_day(10)}, zone="BB"),
    ]
    together = daily_results(pd.concat(frames, ignore_index=True))
    apart = pd.concat([daily_results(f) for f in frames], ignore_index=True)
    for column in ("revenue_perfect", "revenue_naive"):
        assert together[column].fillna(0).to_numpy() == pytest.approx(
            apart[column].fillna(0).to_numpy()
        )


def test_summary_compares_both_strategies_over_the_same_days():
    prices = cheap_then_dear()
    days = {"2024-12-30": prices, "2024-12-31": prices, "2025-01-01": prices}
    summary = zone_year_summary(daily_results(hourly_frame(days)))

    assert summary.index.tolist() == [("TT", 2024), ("TT", 2025)]
    assert summary.loc[("TT", 2024), "days"] == 1  # the first day of the sample is dropped
    assert summary.loc[("TT", 2025), "days"] == 1
    for row in summary.itertuples():
        assert row.uncertainty_cost == pytest.approx(row.perfect - row.naive, abs=0.1)
        assert row.capture_rate_pct == pytest.approx(100, abs=0.1)
        assert row.mwh_discharged == pytest.approx(DELIVERED_MWH, abs=0.01)


# --- loading the prices ------------------------------------------------------

def test_quarter_hourly_prices_are_averaged_to_hours(tmp_path):
    csv = tmp_path / "ZZ.csv"
    pd.DataFrame({
        "utc": pd.date_range("2025-10-01", periods=8, freq="15min", tz="UTC"),
        "price_eur_mwh": [0.0, 10, 20, 30, 100, 100, 100, 100],
    }).to_csv(csv, index=False)

    assert build_db.hourly_series(csv).tolist() == [15.0, 100.0]


def test_the_repeated_autumn_hour_is_kept_once():
    utc = pd.date_range("2024-10-27 00:00", periods=6, freq="1h", tz="UTC")
    hourly = pd.Series(np.arange(6.0), index=utc, name="price_eur_mwh")

    out = build_db.to_market_time(hourly)

    # 00:00 and 01:00 UTC both fall on 02:00 local, either side of the clock change
    assert out["datetime"].tolist() == [
        "2024-10-27 02:00", "2024-10-27 03:00", "2024-10-27 04:00",
        "2024-10-27 05:00", "2024-10-27 06:00",
    ]
    assert out["price_eur_mwh"].iloc[0] == 0.0  # the summer-time hour is the one kept


def test_hours_outside_the_sample_years_are_dropped():
    utc = pd.date_range("2023-12-31 22:00", periods=4, freq="1h", tz="UTC")
    out = build_db.to_market_time(pd.Series(np.arange(4.0), index=utc, name="price_eur_mwh"))
    assert out["datetime"].tolist() == ["2024-01-01 00:00", "2024-01-01 01:00", "2024-01-01 02:00"]


@pytest.mark.parametrize(
    ("utc", "local"),
    [
        ("2024-01-15 11:00", "2024-01-15 12:00"),  # CET, one hour ahead of UTC
        ("2024-06-15 10:00", "2024-06-15 12:00"),  # CEST, two hours ahead
        ("2025-11-05 11:00", "2025-11-05 12:00"),  # after the switch to 15-minute prices
    ],
)
def test_database_prices_match_the_raw_files(con, utc, local):
    raw = pd.read_csv(build_db.RAW_DIR / "HR.csv", parse_dates=["utc"]).set_index("utc")
    start = pd.Timestamp(utc, tz="UTC")
    hour = raw.loc[start:start + pd.Timedelta("45min"), "price_eur_mwh"]
    stored = con.execute(
        "SELECT price_eur_mwh FROM da_prices WHERE zone = 'HR' AND datetime = ?", (local,)
    ).fetchone()[0]
    assert stored == pytest.approx(round(hour.mean(), 2))


# --- the database and the SQL ------------------------------------------------

def test_every_query_returns_rows(con, statements):
    for name, sql in statements.items():
        assert len(pd.read_sql_query(sql, con)) > 0, name


def test_hours_per_zone_and_year(con, statements):
    coverage = pd.read_sql_query(statements["coverage"], con)
    assert set(coverage["zone"]) == {"HR", "HU", "SI"}
    for row in coverage.itertuples():
        year = int(row.year)
        expected = 24 * (366 if calendar.isleap(year) else 365)
        assert row.hours == expected - 1, f"{row.zone} {year}"  # the repeated hour is dropped


def test_all_zones_share_the_same_hours(con):
    odd = con.execute(
        "SELECT datetime FROM da_prices GROUP BY datetime HAVING COUNT(*) <> 3"
    ).fetchall()
    assert odd == []


def test_local_time_only_jumps_at_the_spring_clock_change(con):
    stamps = pd.read_sql_query(
        "SELECT DISTINCT datetime FROM da_prices ORDER BY datetime", con
    )["datetime"]
    gaps = pd.to_datetime(stamps).diff().dropna().value_counts()
    assert gaps[pd.Timedelta("2h")] == 2  # one spring forward in each year
    assert gaps.drop(pd.Timedelta("2h")).index.tolist() == [pd.Timedelta("1h")]


def test_monthly_aggregates_match_pandas(con, statements, prices):
    from_sql = pd.read_sql_query(statements["monthly_average"], con).set_index(["zone", "month"])
    grouped = prices.assign(month=prices["day"].str[:7]).groupby(["zone", "month"])[
        "price_eur_mwh"
    ]
    assert np.allclose(from_sql["avg_price"], grouped.mean().reindex(from_sql.index), atol=0.01)
    assert np.allclose(from_sql["min_price"], grouped.min().reindex(from_sql.index), atol=0.01)
    assert np.allclose(from_sql["max_price"], grouped.max().reindex(from_sql.index), atol=0.01)
    assert np.allclose(
        from_sql["std_price"], grouped.std(ddof=0).reindex(from_sql.index), atol=0.01
    )


def test_negative_hour_counts_match_pandas(con, statements, prices):
    from_sql = pd.read_sql_query(statements["negative_hours"], con).set_index(["zone", "year"])
    counted = (
        prices.assign(year=prices["day"].str[:4])
        .query("price_eur_mwh < 0")
        .groupby(["zone", "year"])
        .size()
    )
    assert (from_sql["negative_hours"] == counted.reindex(from_sql.index)).all()
    assert (from_sql["pct_negative"] > 0).all()
    assert (from_sql["min_price"] < 0).all()


def test_spread_join_does_not_fan_out(con, statements):
    spreads = pd.read_sql_query(statements["hourly_spreads"], con)
    hours = con.execute("SELECT COUNT(*) FROM da_prices WHERE zone = 'HR'").fetchone()[0]
    assert set(spreads["pair"]) == {"HR-HU", "HR-SI", "HU-SI"}
    assert len(spreads) == 3 * hours


def test_spread_summary_matches_the_hourly_spreads(con, statements):
    hourly = pd.read_sql_query(statements["hourly_spreads"], con)
    summary = pd.read_sql_query(statements["spread_summary"], con).set_index(["pair", "year"])
    grouped = hourly.assign(year=hourly["datetime"].str[:4]).groupby(["pair", "year"])[
        "spread_eur_mwh"
    ]

    assert np.allclose(summary["mean_spread"], grouped.mean().reindex(summary.index), atol=0.01)
    assert np.allclose(
        summary["mean_abs_spread"],
        grouped.apply(lambda s: s.abs().mean()).reindex(summary.index),
        atol=0.01,
    )
    assert np.allclose(
        summary["pct_within_50c"],
        100 * grouped.apply(lambda s: (s.abs() <= 0.5).mean()).reindex(summary.index),
        atol=0.2,
    )
    assert (summary["pct_converged"] <= summary["pct_within_50c"]).all()


def test_spread_heatmap_matches_the_hourly_spreads(con, statements):
    hourly = pd.read_sql_query(statements["hourly_spreads"], con)
    grid = pd.read_sql_query(statements["spread_by_month_hour"], con).set_index(
        ["pair", "month", "hour"]
    )
    expected = (
        hourly.assign(month=hourly["datetime"].str[:7])
        .groupby(["pair", "month", "hour"])["spread_eur_mwh"]
        .mean()
    )
    assert len(grid) == 3 * 24 * 24  # three pairs, 24 months, 24 hours
    assert np.allclose(grid["mean_spread"], expected.reindex(grid.index), atol=0.01)


def test_hr_hu_spread_is_the_difference_between_the_two_zones(con, statements):
    spread = con.execute(
        "SELECT a.price_eur_mwh - b.price_eur_mwh FROM da_prices a JOIN da_prices b"
        " ON b.datetime = a.datetime WHERE a.zone = 'HR' AND b.zone = 'HU'"
        " AND a.datetime = '2024-07-15 19:00'"
    ).fetchone()[0]
    hourly = pd.read_sql_query(statements["hourly_spreads"], con)
    row = hourly.query("pair == 'HR-HU' and datetime == '2024-07-15 19:00'")
    assert row["spread_eur_mwh"].item() == pytest.approx(spread, abs=0.01)


def test_top_daily_range_is_the_actual_top_twenty(con, statements, prices):
    top = pd.read_sql_query(statements["top_daily_range"], con)
    ranges = prices.groupby(["zone", "day"])["price_eur_mwh"].agg(lambda s: s.max() - s.min())

    assert (top["price_range"] == (top["max_price"] - top["min_price"]).round(2)).all()
    for zone, group in top.groupby("zone"):
        assert group["rank"].tolist() == list(range(1, 21))
        assert group["price_range"].tolist() == pytest.approx(
            ranges[zone].nlargest(20).round(2).tolist()
        )


def test_real_days_stay_inside_the_bound(prices):
    july = prices.query("zone == 'HR' and day.str.startswith('2024-07')")
    daily = daily_results(july)
    assert len(daily) == 31

    for row in daily.itertuples():
        day_prices = july.loc[july["day"] == row.day, "price_eur_mwh"].to_numpy()
        assert 0 <= row.revenue_perfect <= unordered_bound(day_prices) + 1e-6
        assert row.mwh_discharged == pytest.approx(DELIVERED_MWH)
        assert row.price_range == pytest.approx(day_prices.max() - day_prices.min())
