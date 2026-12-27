"""The file that step 2 hands to step 3: what the fund wants to hold, decided at each full hour.

    hour     when it was decided (UTC). It is filled one hour later.
    symbol   for example BTCUSDT
    weight   signed share of the fund's equity: 0.05 is a 5% long, -0.05 a 5% short

An hour without rows is a missed decision: the positions are kept. An hour with nothing to hold has the single row CASH, 0.
"""
import hashlib
from pathlib import Path

import numpy as np
import pandas as pd

COLUMNS = ["hour", "symbol", "weight"]
CASH = "CASH"


def check(c: pd.DataFrame, max_gross: float = 1.0) -> pd.DataFrame:
    """The same rows in order, or an error that says what is wrong."""
    if list(c.columns) != COLUMNS:
        raise ValueError(f"columns must be {COLUMNS}")
    if c.empty:
        raise ValueError("no compositions")
    c = c.assign(hour=pd.to_datetime(c["hour"], utc=True).dt.as_unit("ms"), symbol=c["symbol"].astype(str), weight=c["weight"].astype(float))
    if (c["hour"] != c["hour"].dt.floor("h")).any():
        raise ValueError("decisions must be at full hours")
    if c.duplicated(["hour", "symbol"]).any():
        raise ValueError("a symbol appears twice in an hour")
    if not np.isfinite(c["weight"]).all():
        raise ValueError("weights must be finite numbers")
    if (c.loc[c["symbol"] == CASH, "weight"] != 0).any():
        raise ValueError(f"{CASH} only marks an hour with nothing to hold: its weight must be 0")
    gross = c["weight"].abs().groupby(c["hour"]).sum()
    if (gross > max_gross + 1e-9).any():
        raise ValueError(f"gross exposure of {gross.max():.2f} at {gross.idxmax()}, above {max_gross}")
    return c.sort_values(["hour", "symbol"], ignore_index=True)


def from_wide(w: pd.DataFrame) -> pd.DataFrame:
    """From a table with one row per hour and one column per symbol. A row of zeros becomes CASH, and a row of NaN a missed hour."""
    w = w[w.notna().any(axis=1)].fillna(0.0)
    long = w.rename_axis("hour").rename_axis("symbol", axis=1).stack().rename("weight").reset_index()
    long = long[long["weight"] != 0]
    flat = w.index[(w == 0).all(axis=1)]
    return check(pd.concat([long, pd.DataFrame({"hour": flat, "symbol": CASH, "weight": 0.0})], ignore_index=True)[COLUMNS] if len(flat) else long[COLUMNS])


def to_wide(c: pd.DataFrame) -> pd.DataFrame:
    """One row per decided hour, one column per symbol."""
    return c.pivot(index="hour", columns="symbol", values="weight").fillna(0.0).drop(columns=CASH, errors="ignore")


def read(path) -> pd.DataFrame:
    """One file, or all those of a folder together: an hour can't be in two of them."""
    path = Path(path)
    files = sorted(p for p in path.iterdir() if p.suffix in (".parquet", ".csv")) if path.is_dir() else [path]
    if not files:
        raise ValueError(f"no compositions in {path}")
    parts = [check(pd.read_csv(p) if p.suffix == ".csv" else pd.read_parquet(p)) for p in files]
    if sum(p["hour"].nunique() for p in parts) != len(set().union(*(p["hour"] for p in parts))):
        raise ValueError("an hour appears in two files")
    return check(pd.concat(parts, ignore_index=True))


def write(c: pd.DataFrame, path) -> str:
    """Saves the file and returns its SHA-256."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    check(c).to_parquet(path, index=False, compression="zstd")
    return sha256(path)


def sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
