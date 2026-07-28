-- Named blocks so the notebook can pull one statement at a time. Also runs whole:
--     sqlite3 -header -column data/prices.db < sql/queries.sql

-- name: coverage
-- sanity check on what was loaded
SELECT zone,
       substr(datetime, 1, 4)                        AS year,
       COUNT(*)                                      AS hours,
       ROUND(AVG(price_eur_mwh), 2)                  AS avg_price,
       ROUND(MIN(price_eur_mwh), 2)                  AS min_price,
       ROUND(MAX(price_eur_mwh), 2)                  AS max_price
FROM da_prices
GROUP BY zone, year
ORDER BY zone, year;

-- name: monthly_average
-- population standard deviation written out, SQLite has no aggregate for it
SELECT zone,
       substr(datetime, 1, 7)                        AS month,
       COUNT(*)                                      AS hours,
       ROUND(AVG(price_eur_mwh), 2)                  AS avg_price,
       ROUND(MIN(price_eur_mwh), 2)                  AS min_price,
       ROUND(MAX(price_eur_mwh), 2)                  AS max_price,
       ROUND(SQRT(AVG(price_eur_mwh * price_eur_mwh)
                  - AVG(price_eur_mwh) * AVG(price_eur_mwh)), 2) AS std_price
FROM da_prices
GROUP BY zone, month
ORDER BY zone, month;

-- name: hourly_spreads
-- positive spread = zone_a settled above zone_b that hour
WITH pairs(zone_a, zone_b) AS (
    VALUES ('HR', 'HU'), ('HR', 'SI'), ('HU', 'SI')
)
SELECT p.zone_a || '-' || p.zone_b                   AS pair,
       a.datetime                                    AS datetime,
       substr(a.datetime, 1, 10)                     AS day,
       CAST(substr(a.datetime, 12, 2) AS INTEGER)    AS hour,
       ROUND(a.price_eur_mwh - b.price_eur_mwh, 2)   AS spread_eur_mwh
FROM pairs p
JOIN da_prices a ON a.zone = p.zone_a
JOIN da_prices b ON b.zone = p.zone_b AND b.datetime = a.datetime
ORDER BY pair, datetime;

-- name: spread_summary
-- pct_converged wants an exact match, which stops working from 2025-10 when hourly
-- prices became averages of four. Compare years on pct_within_50c.
WITH pairs(zone_a, zone_b) AS (
    VALUES ('HR', 'HU'), ('HR', 'SI'), ('HU', 'SI')
),
spreads AS (
    SELECT p.zone_a || '-' || p.zone_b               AS pair,
           substr(a.datetime, 1, 4)                  AS year,
           a.price_eur_mwh - b.price_eur_mwh         AS spread
    FROM pairs p
    JOIN da_prices a ON a.zone = p.zone_a
    JOIN da_prices b ON b.zone = p.zone_b AND b.datetime = a.datetime
)
SELECT pair,
       year,
       COUNT(*)                                                       AS hours,
       ROUND(AVG(spread), 2)                                          AS mean_spread,
       ROUND(AVG(ABS(spread)), 2)                                     AS mean_abs_spread,
       ROUND(100.0 * SUM(CASE WHEN ABS(spread) < 0.01 THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct_converged,
       ROUND(100.0 * SUM(CASE WHEN ABS(spread) <= 0.5 THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct_within_50c,
       ROUND(100.0 * SUM(CASE WHEN spread > 0 THEN 1 ELSE 0 END) / COUNT(*), 1)         AS pct_a_dearer,
       ROUND(MAX(ABS(spread)), 2)                                     AS max_abs_spread
FROM spreads
GROUP BY pair, year
ORDER BY pair, year;

-- name: spread_by_month_hour
-- feeds the heatmap
WITH pairs(zone_a, zone_b) AS (
    VALUES ('HR', 'HU'), ('HR', 'SI'), ('HU', 'SI')
)
SELECT p.zone_a || '-' || p.zone_b                   AS pair,
       substr(a.datetime, 1, 7)                      AS month,
       CAST(substr(a.datetime, 12, 2) AS INTEGER)    AS hour,
       ROUND(AVG(a.price_eur_mwh - b.price_eur_mwh), 2) AS mean_spread
FROM pairs p
JOIN da_prices a ON a.zone = p.zone_a
JOIN da_prices b ON b.zone = p.zone_b AND b.datetime = a.datetime
GROUP BY pair, month, hour
ORDER BY pair, month, hour;

-- name: negative_hours
-- negative prices are the cheap end of the arbitrage window
SELECT zone,
       substr(datetime, 1, 4)                                              AS year,
       COUNT(*)                                                            AS hours,
       SUM(CASE WHEN price_eur_mwh < 0 THEN 1 ELSE 0 END)                  AS negative_hours,
       ROUND(100.0 * SUM(CASE WHEN price_eur_mwh < 0 THEN 1 ELSE 0 END) / COUNT(*), 2) AS pct_negative,
       SUM(CASE WHEN price_eur_mwh = 0 THEN 1 ELSE 0 END)                  AS zero_hours,
       ROUND(MIN(price_eur_mwh), 2)                                        AS min_price
FROM da_prices
GROUP BY zone, year
ORDER BY zone, year;

-- name: negative_hours_by_month
SELECT zone,
       substr(datetime, 1, 7)                                              AS month,
       SUM(CASE WHEN price_eur_mwh < 0 THEN 1 ELSE 0 END)                  AS negative_hours,
       COUNT(*)                                                            AS hours,
       ROUND(100.0 * SUM(CASE WHEN price_eur_mwh < 0 THEN 1 ELSE 0 END) / COUNT(*), 2) AS pct_negative
FROM da_prices
GROUP BY zone, month
ORDER BY zone, month;

-- name: top_daily_range
-- the range is the ceiling on what one cycle can earn before losses
WITH daily AS (
    SELECT zone,
           substr(datetime, 1, 10)                   AS day,
           COUNT(*)                                  AS hours,
           MIN(price_eur_mwh)                        AS min_price,
           MAX(price_eur_mwh)                        AS max_price,
           MAX(price_eur_mwh) - MIN(price_eur_mwh)   AS price_range
    FROM da_prices
    GROUP BY zone, day
),
ranked AS (
    SELECT zone, day, hours, min_price, max_price, price_range,
           ROW_NUMBER() OVER (PARTITION BY zone ORDER BY price_range DESC) AS rank
    FROM daily
)
SELECT zone, rank, day, hours,
       ROUND(min_price, 2)   AS min_price,
       ROUND(max_price, 2)   AS max_price,
       ROUND(price_range, 2) AS price_range
FROM ranked
WHERE rank <= 20
ORDER BY zone, rank;

-- name: prices_hourly
-- input for the battery model and the Excel export
SELECT zone,
       datetime,
       substr(datetime, 1, 10)                    AS day,
       CAST(substr(datetime, 12, 2) AS INTEGER)   AS hour,
       price_eur_mwh
FROM da_prices
ORDER BY zone, datetime;
