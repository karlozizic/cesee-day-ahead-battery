DROP TABLE IF EXISTS da_prices;

CREATE TABLE da_prices (
    zone          TEXT NOT NULL,  -- bidding zone code: HR, HU, SI
    datetime      TEXT NOT NULL,  -- market local time (CET/CEST), 'YYYY-MM-DD HH:MM'
    price_eur_mwh REAL NOT NULL,
    PRIMARY KEY (zone, datetime)
);

CREATE INDEX idx_da_prices_datetime ON da_prices (datetime);
