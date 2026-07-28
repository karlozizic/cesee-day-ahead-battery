# Power BI report spec

Three pages over `outputs/cesee_battery_analysis.xlsx`: what prices did, where the
zones diverge, what the battery was worth.

## Source

Get Data > Excel workbook > `outputs/cesee_battery_analysis.xlsx`. Keep the folder
path in a Power Query parameter (`WorkbookFolder`) so the file can move. Refresh is
manual: re-run the notebook, then Refresh in Desktop.

| Sheet | Role | Rows |
| --- | --- | --- |
| `prices_hourly` | fact, hourly price per zone | 52 626 |
| `spreads_hourly` | fact, hourly spread per pair | 52 626 |
| `battery_daily` | fact, daily revenue per zone and strategy | 2 193 |
| `spreads_summary` | reference table | 6 |
| `battery_summary` | reference table | 6 |
| `top_daily_range` | reference table | 60 |

Leave `prices_monthly`, `negative_hours_year`, `negative_hours_month` and
`spreads_month_hour` out. The measures below get the same numbers from the hourly
facts, and importing both invites two answers to one question.

In Power Query: promote headers, then set types by hand. `day` arrives as text, set
it to Date; `datetime` is text `YYYY-MM-DD HH:MM`, set it to DateTime. `month` stays
text, the ISO form sorts as it is. Turn off Auto date/time under File > Options >
Data Load.

## Model

Three calculated dimension tables:

```
dim_date =
ADDCOLUMNS (
    CALENDAR ( DATE ( 2024, 1, 1 ), DATE ( 2025, 12, 31 ) ),
    "Year",      YEAR ( [Date] ),
    "Month",     FORMAT ( [Date], "yyyy-MM" ),
    "MonthName", FORMAT ( [Date], "MMM yyyy" ),
    "Weekday",   FORMAT ( [Date], "ddd" ),
    "IsWeekend", WEEKDAY ( [Date], 2 ) > 5
)

dim_zone = DISTINCT ( prices_hourly[zone] )
dim_pair = DISTINCT ( spreads_hourly[pair] )
dim_hour = SELECTCOLUMNS ( GENERATESERIES ( 0, 23, 1 ), "hour", [Value] )
```

Mark `dim_date` as the date table on `[Date]` and sort `MonthName` by `Month`.

Relationships, all one-to-many single direction from dimension to fact:
`dim_date[Date]` to the `day` column of all three facts, `dim_zone[zone]` to
`prices_hourly` and `battery_daily`, `dim_pair[pair]` to `spreads_hourly`,
`dim_hour[hour]` to `prices_hourly` and `spreads_hourly`.

`dim_zone` deliberately does not reach `spreads_hourly`. A spread belongs to a pair,
not a zone, and a bridge table would let the zone slicer half-filter the spread
visuals. Keep the pair slicer separate.

Hide every key column used only for a relationship.

## Measures

In an empty table called `_Measures`:

```
Hours              = COUNTROWS ( prices_hourly )
Avg Price          = AVERAGE ( prices_hourly[price_eur_mwh] )
Price Volatility   = STDEV.P ( prices_hourly[price_eur_mwh] )
Peak Price         = MAX ( prices_hourly[price_eur_mwh] )
Trough Price       = MIN ( prices_hourly[price_eur_mwh] )

Negative Hours     = CALCULATE ( [Hours], prices_hourly[price_eur_mwh] < 0 )
Negative Hours %   = DIVIDE ( [Negative Hours], [Hours] )

Avg Daily Range =
AVERAGEX (
    VALUES ( dim_date[Date] ),
    CALCULATE ( MAX ( prices_hourly[price_eur_mwh] ) - MIN ( prices_hourly[price_eur_mwh] ) )
)

Mean Spread        = AVERAGE ( spreads_hourly[spread_eur_mwh] )
Mean Abs Spread    = AVERAGEX ( spreads_hourly, ABS ( spreads_hourly[spread_eur_mwh] ) )
Converged Hours %  =
DIVIDE (
    COUNTROWS ( FILTER ( spreads_hourly, ABS ( spreads_hourly[spread_eur_mwh] ) <= 0.5 ) ),
    COUNTROWS ( spreads_hourly )
)

Revenue Perfect    = SUM ( battery_daily[revenue_perfect] )
Revenue Naive      = SUM ( battery_daily[revenue_naive] )
Cost of Uncertainty = [Revenue Perfect] - [Revenue Naive]
Capture Rate       = DIVIDE ( [Revenue Naive], [Revenue Perfect] )
Revenue per MWh Cycled = DIVIDE ( [Revenue Perfect], SUM ( battery_daily[mwh_discharged] ) )
Annualised Revenue = DIVIDE ( [Revenue Perfect], DISTINCTCOUNT ( battery_daily[day] ) ) * 365

Cumulative Revenue =
CALCULATE (
    [Revenue Perfect],
    FILTER ( ALLSELECTED ( dim_date[Date] ), dim_date[Date] <= MAX ( dim_date[Date] ) )
)

Top 10 Days % =
VAR Best = TOPN ( 10, VALUES ( battery_daily[day] ), [Revenue Perfect] )
RETURN DIVIDE ( SUMX ( Best, [Revenue Perfect] ), [Revenue Perfect] )
```

Prices and spreads format as `#,##0.0`, revenue as `#,##0` in thousands, shares as
`0.0%`. `Converged Hours %` uses a half-euro tolerance on purpose: exact equality is
not comparable across the 15-minute switch on 2025-10-01, when hourly figures became
averages of four prices.

## Slicers

One filter row on top of every page: zone (`dim_zone[zone]`, buttons, multi-select),
date (`dim_date[Date]`, between), year (`dim_date[Year]`, dropdown), hour of day
(`dim_hour[hour]`, numeric range, collapsed), weekend (`dim_date[IsWeekend]`,
collapsed). Page 2 swaps the zone slicer for a single-select pair slicer, for the
reason above. Sync date and year across pages.

## Page 1, prices

| Visual | Type | Fields |
| --- | --- | --- |
| KPI row | 4 cards | `Avg Price`, `Price Volatility`, `Negative Hours`, `Avg Daily Range` |
| Monthly price | line | X `dim_date[MonthName]`, Y `Avg Price`, legend `dim_zone[zone]` |
| Negative hours | clustered column | X `dim_date[MonthName]`, Y `Negative Hours`, legend `dim_zone[zone]` |
| Average day shape | line | X `dim_hour[hour]`, Y `Avg Price`, legend `dim_zone[zone]` |
| Widest days | table | `top_daily_range`, sorted by rank |

The day-shape chart carries the report: the midday trough and the evening peak are
what the battery is paid to move energy between.

## Page 2, spreads

| Visual | Type | Fields |
| --- | --- | --- |
| KPI row | 3 cards | `Mean Spread`, `Mean Abs Spread`, `Converged Hours %` |
| Heatmap | matrix | rows `dim_hour[hour]`, columns `dim_date[Month]`, values `Mean Spread`, subtotals off |
| Spread over time | line | X `dim_date[MonthName]`, Y `Mean Spread`, legend `dim_pair[pair]` |
| Spread by hour | clustered column | X `dim_hour[hour]`, Y `Mean Spread`, legend `dim_pair[pair]` |
| Yearly summary | table | `spreads_summary` |

Conditional background colour on the matrix: diverging, min `#2a78d6`, centre
`#f0efec` pinned to zero, max `#e34948`. Set the midpoint by hand or a small positive
spread reads as neutral. Sign convention goes in the title: for `HR-HU`, red means HR
was the dearer zone.

## Page 3, battery value

| Visual | Type | Fields |
| --- | --- | --- |
| KPI row | 4 cards | `Revenue Perfect`, `Cost of Uncertainty`, `Capture Rate`, `Revenue per MWh Cycled` |
| Revenue by zone | clustered column | X `dim_zone[zone]`, Y `Revenue Perfect` and `Revenue Naive`, small multiples `dim_date[Year]` |
| Cumulative revenue | line | X `dim_date[Date]`, Y `Cumulative Revenue`, legend `dim_zone[zone]` |
| Range vs revenue | scatter | X `battery_daily[price_range]`, Y `Revenue Perfect`, details `battery_daily[day]`, legend `dim_zone[zone]` |
| Zone-year detail | table | `battery_summary` |

Label the revenue axes `EUR/MW`, not `EUR`, so the number carries over to another
asset size. The scatter is the check on the model: daily revenue has to rise with the
daily range.

## Formatting

Zone colours fixed on every page so a filter never repaints a series: HR `#2a78d6`,
HU `#eb6834`, SI `#1baf7a`. Pairs reuse the same order.

One y-axis per visual. Two measures on different scales get two visuals, never a
secondary axis. Gridlines `#e1e0d9`, axis text `#898781`, titles left-aligned at
11 pt. Keep every legend, since most visuals encode zone by colour alone. Data
labels only on cards and the revenue columns.
