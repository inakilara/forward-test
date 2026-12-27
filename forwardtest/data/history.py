"""One parquet table per symbol and dataset, built from the archive files.

DATA_DIR/tables/<dataset>/<SYMBOL>.parquet, with a `date` column and hourly rows (one row per settlement for funding).
A file there may be a link to an equal table kept elsewhere: it is read, never written.
"""
import os
from pathlib import Path

import pandas as pd
import requests

from . import archive, tables

COLUMNS = {"klines": tables.KLINES, "premium": tables.PREMIUM, "funding": ["funding_rate"],
           "metrics": list(tables.METRICS)}


def path(dataset, symbol, store):
    return Path(store) / "tables" / dataset / f"{symbol}.parquet"


def load(dataset, symbol, store):
    """The table, or None if there isn't one."""
    p = path(dataset, symbol, store)
    if not p.exists():
        return None
    t = pd.read_parquet(p, columns=["date", *COLUMNS[dataset]]).set_index("date").astype("float64")
    t.index = pd.DatetimeIndex(t.index).as_unit("ms")
    t.index.name = "time"
    return t[~t.index.duplicated(keep="last")].sort_index()


def build(dataset, symbol, periods, store, session=requests, extra=None):
    """Build and save a table from the archive files of `periods` (months or days), plus the rows of `extra`."""
    target = path(dataset, symbol, store)
    if target.is_symlink():
        raise FileExistsError(f"{target} is a link")
    parts = [t for p in periods if (t := archive.load(dataset, symbol, p, store, session)) is not None]
    if extra is not None:
        parts.append(extra)
    if not parts:
        return None
    t = pd.concat(parts)
    if dataset in ("klines", "premium"):            # some monthly files lack whole days that the daily files have
        have = t.index.floor("D").unique()
        holes = pd.date_range(have.min(), have.max(), freq="D").difference(have)
        days = [archive.load(dataset, symbol, f"{d:%Y-%m-%d}", store, session) for d in holes]
        t = pd.concat([t, *[d for d in days if d is not None]])
    if dataset == "metrics":
        t = tables.hourly_metrics(t[~t.index.duplicated(keep="last")].sort_index())
    t = t[~t.index.duplicated(keep="last")].sort_index()
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(f"{target.name}.{os.getpid()}.part")
    t.rename_axis("date").reset_index().to_parquet(part, index=False)
    part.replace(target)
    return t
