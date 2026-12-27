# Binance endpoints: what each one gives, and its limits

Checked on 25 December 2026 by calling them, unless marked *(docs)*, which means taken from Binance's documentation and not tested.
Only public endpoints are used. No key is needed.

## Live API (`https://fapi.binance.com`)

| Data | Endpoint | Rows per call | How far back | Limit |
|---|---|---|---|---|
| Candles | `/fapi/v1/klines` | 1,500 (1,501 is refused) | BTC: 8 September 2019 | Weight 1 below 100 rows, 2 below 500, 5 up to 1,000, 10 above. 2,400 a minute in total |
| Premium | `/fapi/v1/premiumIndexKlines` | 1,500 | BTC: 24 December 2019 | Same weights, same total |
| Funding | `/fapi/v1/fundingRate` | 1,000 | At least one month (not tested further) | Above 200 rows: 100 calls in 5 minutes *(docs)* |
| Open interest | `/futures/data/openInterestHist` | 1,000 worked; 500 *(docs)* | **29 days works, 30 is refused** | 1,000 calls in 5 minutes *(docs)* |
| Long/short ratios | `/futures/data/topLongShortPositionRatio`, `globalLongShortAccountRatio` | same | **same** | 1,000 calls in 5 minutes *(docs, for the second one)* |
| Symbols | `/fapi/v1/exchangeInfo` | all | now | |

Things to know:

- Funding can be asked for all symbols at once. A page may end in the middle of a settlement, so the next page starts at the last time seen and repeated rows are dropped.
- `startTime=0` on the funding endpoint is ignored: it returns the latest rows.
- Funding is stamped a few milliseconds after the hour, by a different amount in each source. Times are rounded to the second.
- `openInterestHist` also returns `CMCCirculatingSupply`. On 24 December it was there for 514 of 515 coins (not for 1000RATSUSDT).
- We assume that the `/futures/data` endpoints share one limit, and stay at 900 calls in 5 minutes. A full snapshot of 515 coins then takes about 5.5 minutes. Candles, premium and funding come first, since they have their own limits.

## Archive (`https://data.binance.vision`)

| Data | Files | Published | From |
|---|---|---|---|
| Candles, premium | monthly and daily | next day, about 10:30–11:00 UTC (candles) | January 2020 (BTC) |
| Funding | **monthly only** | not checked | January 2020 (BTC) |
| Open interest and ratios (`metrics`) | **daily only**, 5-minute rows | next day, about 07:00–07:30 UTC | 1 September 2020 (BTC) |

- Publication times come from the files' own dates for 20–24 December.
- Every file has a SHA-256 checksum, which is verified before the file is saved.
- `metrics` rows are not in time order.
- Older candle files have no header row.
- Some monthly files lack whole days that the daily files have: 47 coins from 26 February 2022 for candles, and several stretches for premium (for example from 29 June 2026). The data step fills them from the daily files.
- **Files can be corrected long after they are published.** Between November and 22 December 2026 Binance rewrote many `metrics` files from 2024 to 15 November 2026. In copies made earlier, parts of July 2025 to November 2026 carry labels five minutes too early, so they show a value five minutes before it existed. The current files are right: on 24 coin-days from 2023 to 2026, the price implied by open interest value / open interest matched the mark price at the labelled minute within about 1 bp, and not five minutes either side.
- Funding on stock perpetuals can have two rows in the same hour, one second apart. No crypto perpetual had this between September 2021 and November 2026.
- The archive keeps delisted coins.
- Open interest older than 29 days exists only here, so the archive can repair a lost history, but not within the hour.

## Does a day downloaded live equal the archive?

24 December 2026, all 515 crypto perpetuals, downloaded from the API on 25 December:

| Data | Coins | Rows | Result |
|---|---|---|---|
| Candles | 515 | 12,360 | identical |
| Premium | 515 | 12,360 | identical |
| Open interest | 515 | 148,318 | identical |
| Long/short ratios | 515 | 148,318 | equal within the API's rounding |
| Funding (November, all 773 symbols in both) | 773 | 111,214 | identical |

- The API sends ratios with four decimals and the archive with eight. The account ratio is also computed from an already rounded share, so its rounding error grows with the ratio (about 0.0008 at a ratio of 3).
- Where the archive writes an open interest of 0, the API leaves the row out (one row that day). Both are treated as missing.
- Funding is compared by month, because the archive has no daily funding files. The API also returned four symbols that the archive lacks for November: AERGOUSDT, BDXNUSDT, BTCSTUSDT and SXPUSDT.

