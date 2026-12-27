"""Step 3. From compositions to money: every hour, what the fund made or lost with prices, funding and costs.

Produces, in the output folder:

    hourly.parquet   equity, price, funding, cost, traded, gross and net exposure, missed decisions
    coins.parquet    the same price, funding, cost and traded amount for each coin, and its weight after trading
    daily.csv        one row per complete UTC day: return, and the part of it that came from each source
"""
from pathlib import Path

import pandas as pd

from ..data import history
from ..fund import compositions
from . import book

HOUR = pd.Timedelta("1h")


def market(symbols, first, last, store):
    """Prices at each full hour, and the funding settled at it."""
    hours = pd.date_range(first, last, freq="h").as_unit("ms")
    prices, funding = {}, {}
    for s in symbols:
        k, f = history.load("klines", s, store), history.load("funding", s, store)
        if k is None or f is None:
            raise FileNotFoundError(f"no data for {s}: run the data step")
        prices[s] = k["close"].set_axis(k.index + HOUR).reindex(hours)  # a candle's close is the price when it ends
        funding[s] = f["funding_rate"].groupby(f.index.round("h")).sum().reindex(hours).fillna(0.0)
    return pd.DataFrame(prices, hours), pd.DataFrame(funding, hours)


def by_day(hourly):
    """Complete UTC days. The parts add up to the simple sum of the hourly returns, not to the compounded return."""
    r = book.daily_returns(hourly["equity"])
    before = hourly["equity"] - hourly["price"] - hourly["funding"] + hourly["cost"]
    day = (hourly.index - HOUR).floor("D")  # what happens at 00:00 closes the day before
    part = pd.DataFrame({"price": hourly["price"] / before, "funding": hourly["funding"] / before, "cost": -hourly["cost"] / before,
                         "turnover": hourly["traded"] / before}).groupby(day).sum()
    part = part.join(hourly[["gross", "net"]].groupby(day).mean()).join(hourly["missed"].groupby(day).sum())
    return pd.DataFrame({"return": r}).join(part).rename_axis("day")


def run(composition_file, store, out, costs_bp, equity=1.0):
    """`costs_bp`: the first cost is the one of the record, the others are only for comparison."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    want = compositions.to_wide(compositions.read(composition_file))
    prices, funding = market(want.columns, want.index[0], want.index[-1] + 2 * HOUR, store)  # the last one is held for its hour
    hourly, coins = book.replay(prices, want, funding, costs_bp[0] / 1e4, equity=equity)
    hourly.loc[hourly.index[-1], "missed"] = False  # the end of the file isn't a missed decision
    hourly = hourly[1:]  # the first decision is filled one hour later
    daily = by_day(hourly)
    for bp in costs_bp[1:]:
        other, _ = book.replay(prices, want, funding, bp / 1e4, equity=equity)
        daily[f"return_{bp:g}bp"] = book.daily_returns(other["equity"][1:])
    hourly.rename_axis("hour").to_parquet(out / "hourly.parquet")
    coins.to_parquet(out / "coins.parquet", index=False)
    daily.to_csv(out / "daily.csv")
    print(f"accounting: {len(hourly)} hours, {len(want.columns)} symbols, {len(daily)} complete days, "
          f"{int(hourly['missed'].sum())} missed decisions, {int((hourly['unpriced'] > 0).sum())} hours with a coin without price", flush=True)
    return hourly, coins, daily
