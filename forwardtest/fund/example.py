"""Example fund, to show how the pipeline works. It isn't the fund of this record, and it isn't meant to make money.

Once a day, at 00:00 UTC, it buys the coins of a fixed list that rose most over the last 30 days and shorts those that
rose least, in equal weights, half long and half short. The target is repeated every hour until the next day. The list is
of coins that are large today, so its past results are flattered.
"""
import pandas as pd

from ..data import history
from . import compositions


def needs(options):
    return {"symbols": options["symbols"], "history": options["lookback_days"] + 1}


def decide(store, first, last, options):
    close = {s: t["close"] for s in options["symbols"] if (t := history.load("klines", s, store)) is not None}
    close = pd.DataFrame(close)
    close.index = close.index + pd.Timedelta("1h")  # a candle is known when it ends
    daily = close[close.index.hour == 0]
    change = daily / daily.shift(options["lookback_days"], freq="D").reindex(daily.index) - 1
    n, gross = options["names_a_side"], options["gross"]
    rank = change.rank(axis=1, method="first")
    count = change.notna().sum(axis=1)
    w = (rank.gt(count - n, axis=0).astype(float) - rank.le(n).astype(float)) * gross / (2 * n)
    w[count < 2 * n] = 0.0
    hours = pd.date_range(first, last, freq="h")
    return compositions.from_wide(w.reindex(hours.union(w.index)).ffill(limit=23).reindex(hours))
