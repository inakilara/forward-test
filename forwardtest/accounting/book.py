"""Paper book of perpetual futures: units, prices, funding and costs.

What happens at each full hour, in this order:

1. The units held since the last hour gain or lose with the price. Losses are charged in full, with no liquidation shortcut.
2. Funding settled at that hour is charged on the notional held into it. Longs pay a positive rate and shorts receive it.
3. If there is a target, every coin is brought to it: units = target x equity / price. The traded notional pays the cost.

A target is a signed share of equity. It is decided one hour before it is filled; see `replay`.
"""
import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

COST = 4e-4


@dataclass
class Hour:
    """What one hour did to the book, in the currency of the equity."""
    equity: float
    price: float
    funding: float
    cost: float
    traded: float
    gross: float  # notional held after trading, as a share of equity
    unpriced: list[str]  # coins that were held or wanted, but had no price: not traded
    coins: dict[str, tuple]  # coin -> (price, funding, cost, traded), adding up to the totals above


@dataclass
class Book:
    equity: float = 1.0
    units: dict[str, float] = field(default_factory=dict)
    prices: dict[str, float] = field(default_factory=dict)  # last known price of each coin held

    def step(self, prices: Mapping[str, float], funding: Mapping[str, float] | None = None,
             targets: Mapping[str, float] | None = None, cost: float = COST) -> Hour:
        """One full hour. `targets=None` keeps the units (a missed decision); `targets={}` closes everything."""
        now = {c: float(p) for c, p in prices.items() if p is not None and math.isfinite(p)}
        if any(p <= 0 for p in now.values()):
            raise ValueError("prices must be positive")
        if targets is not None and not all(math.isfinite(w) for w in targets.values()):
            raise ValueError("targets must be finite numbers")
        last = {c: now.get(c, self.prices[c]) for c in self.units}  # a coin without a price keeps its last one

        rates = {c: r for c, r in (funding or {}).items() if r and math.isfinite(r)}
        won = {c: u * (last[c] - self.prices[c]) for c, u in self.units.items()}
        due = {c: u * last[c] * rates.get(c, 0.0) for c, u in self.units.items()}
        gain, paid = math.fsum(won.values()), math.fsum(due.values())
        self.equity += gain - paid
        self.prices = last

        moved, unpriced = {}, [c for c in self.units if c not in now]
        if self.equity <= 0:
            targets = {}  # nothing left to size a position with
        if targets is not None:
            equity, new = self.equity, {c: u for c, u in self.units.items() if c not in now}
            unpriced += [c for c, w in targets.items() if w and c not in now and c not in self.units]
            for c in sorted((set(targets) | set(self.units)) & set(now)):
                units = targets.get(c, 0.0) * equity / now[c]
                moved[c] = abs(units - self.units.get(c, 0.0)) * now[c]
                if units:
                    new[c] = units
            self.equity -= cost * math.fsum(moved.values())
            self.units, self.prices = new, {c: now.get(c, last.get(c)) for c in new}

        notional = math.fsum(abs(u) * self.prices[c] for c, u in self.units.items())
        coins = {c: (won.get(c, 0.0), -due.get(c, 0.0), cost * moved.get(c, 0.0), moved.get(c, 0.0)) for c in sorted(won.keys() | moved.keys())}
        traded = math.fsum(moved.values())
        return Hour(self.equity, gain, -paid, cost * traded, traded, notional / self.equity if self.equity > 0 else 0.0, sorted(unpriced), coins)

    def weights(self) -> dict[str, float]:
        """Signed notional of each coin divided by equity."""
        return {c: u * self.prices[c] / self.equity for c, u in self.units.items()}

    def state(self) -> dict:
        """Everything needed to go on later: `Book(**state)`."""
        return asdict(self)


def replay(prices: pd.DataFrame, targets: pd.DataFrame, funding: pd.DataFrame | None = None, cost: float = COST,
           delay: int = 1, equity: float = 1.0, gone: int = 6) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Runs a book over history. Rows are full hours, columns are coins.

    prices   price at that hour (close of the candle that ends there)
    funding  rate settled at that hour
    targets  decided at that hour, filled `delay` hours later. A missing row, or one with only NaN, is a missed decision:
             the units are kept. A NaN next to other targets counts as zero.
    gone     a coin held without a price for this many hours has been delisted: closed at its last price.

    Returns one row per hour, and one row per hour and coin: price, funding, cost, traded and the weight held afterwards.
    """
    step = pd.Timedelta(hours=1)
    for x in (prices, targets, funding):
        if x is not None and not (x.columns.is_unique and x.index.is_unique):
            raise ValueError("a coin or an hour appears twice")
    if len(prices) > 1 and not (np.diff(prices.index) == step).all():
        raise ValueError("prices must have one row for every hour")
    book, hours, parts, silent = Book(equity), [], [], {}
    coins = list(prices.columns)
    column = {c: i for i, c in enumerate(coins)}
    if extra := set(targets.columns) - set(coins):
        raise ValueError(f"targets without a price column: {sorted(extra)[:5]}")
    want = targets.reindex(index=prices.index - delay * step, columns=coins).to_numpy(float)
    rate = np.zeros(prices.shape) if funding is None else funding.reindex(index=prices.index, columns=coins).fillna(0.0).to_numpy()
    for t, p, f, w in zip(prices.index, prices.to_numpy(float), rate, want, strict=True):
        missed = bool(np.isnan(w).all())
        target = None if missed else {coins[i]: float(w[i]) for i in np.flatnonzero(np.nan_to_num(w))}
        use = book.units.keys() | (target or {}).keys()
        now = {c: float(p[column[c]]) for c in use}
        silent = {c: silent.get(c, 0) + 1 for c in book.units if math.isnan(now[c])}
        if delisted := [c for c, n in silent.items() if n >= gone]:
            now |= {c: book.prices[c] for c in delisted}
            target = {c: x for c, x in (book.weights() if missed else target).items() if c not in delisted}
        h = book.step(now, {c: float(f[column[c]]) for c in use}, target, cost)
        held = book.weights() if h.equity > 0 else {}
        hours.append((h.equity, h.price, h.funding, h.cost, h.traded, h.gross, math.fsum(held.values()), missed, len(h.unpriced)))
        parts += [(t, c, *v, held.get(c, 0.0)) for c, v in h.coins.items()]
    return (pd.DataFrame(hours, prices.index, ["equity", "price", "funding", "cost", "traded", "gross", "net", "missed", "unpriced"]),
            pd.DataFrame(parts, columns=["hour", "symbol", "price", "funding", "cost", "traded", "weight"]))


def daily_returns(equity: pd.Series) -> pd.Series:
    """Return of each complete UTC day, from one 00:00 to the next, labelled with the date of the day."""
    close = equity[equity.index == equity.index.normalize()]
    if len(close) > 1 and not (np.diff(close.index) == pd.Timedelta("1D")).all():
        raise ValueError("a midnight is missing")
    return (close / close.shift(1) - 1).iloc[1:].set_axis(close.index[:-1])
