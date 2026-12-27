"""Step 1. Downloads what is missing and leaves one table per symbol in DATA_DIR/tables (see `history.py`).

Everything comes from Binance's public archive, checksum-verified, except the funding of the current month: the archive
only has it by month, so it is read from the API.
"""
import json
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
import requests

from . import archive, history, live


def _covered(store, dataset):
    p = Path(store) / "tables" / dataset / "covered.json"
    return p, json.loads(p.read_text()) if p.exists() else {}


def _files(dataset, symbol, first, last, session):
    """Archive files from `first` to `last` (days): whole months where there are, and days after them."""
    months = []
    if "monthly" in archive.PERIODS[dataset]:
        months = [m for m in archive.periods(dataset, symbol, "monthly", session) if f"{first:%Y-%m}" <= m <= f"{last:%Y-%m}"]
    if "daily" not in archive.PERIODS[dataset]:
        return months
    after = f"{pd.Period(months[-1]).end_time:%Y-%m-%d}" if months else ""
    return months + [d for d in archive.periods(dataset, symbol, "daily", session) if f"{first:%Y-%m-%d}" <= d <= f"{last:%Y-%m-%d}" and d > after]


def _build(dataset, symbol, first, last, store, extra):
    with requests.Session() as session:
        t = history.build(dataset, symbol, _files(dataset, symbol, first, last, session), store, session, extra)
    return 0 if t is None else len(t)


def run(store, symbols, datasets, first, last, workers=8):
    """Tables of every symbol from `first` to `last`. What is already there is kept, and linked tables are never written."""
    now = pd.Timestamp.now("UTC")
    first, last = first.floor("D"), min(last, now).floor("D")
    failed = {}
    for dataset in datasets:
        note, have = _covered(store, dataset)
        want = [str(first.date()), str(last.date())]
        linked = [s for s in symbols if history.path(dataset, s, store).is_symlink()]
        todo = [s for s in symbols if s not in linked and not (s in have and have[s][0] <= want[0] and have[s][1] >= want[1])]
        print(f"data: {dataset}: {len(symbols)} symbols, {len(todo)} to download, {len(linked)} linked", flush=True)
        if not todo:
            continue
        recent = {}
        if dataset == "funding":
            months = archive.periods("funding", "BTCUSDT", "monthly")
            start = max(first, pd.Timestamp(months[-1], tz="UTC") + pd.offsets.MonthBegin(1))
            if start <= last:
                print(f"data: funding from {start:%Y-%m-%d} comes from the API", flush=True)
                recent = live.funding_history(int(start.timestamp() * 1000), int((last + pd.Timedelta("1D")).timestamp() * 1000) - 1, symbols=todo)
        with ProcessPoolExecutor(workers) as pool:
            jobs = {pool.submit(_build, dataset, s, *(pd.Timestamp(min(want[0], have[s][0]) if s in have else want[0]),
                                                      pd.Timestamp(max(want[1], have[s][1]) if s in have else want[1])), store, recent.get(s)): s for s in todo}
            for i, f in enumerate(as_completed(jobs), 1):
                s = jobs[f]
                try:
                    if not f.result():
                        failed[dataset, s] = "the archive has no data"
                except Exception as e:
                    failed[dataset, s] = repr(e)
                else:
                    # the archive is about a day late: the newest days are asked for again next time
                    done = min(last, (now - pd.Timedelta("2D")).floor("D"))
                    old = have.get(s, want)
                    have[s] = [min(want[0], old[0]), max(str(done.date()), old[1] if s in have else "")]
                print(f"data: {dataset}: {100 * i // len(todo)}%| | {i}/{len(todo)} [{s}]", flush=True)
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(json.dumps(have, indent=0, sort_keys=True))
    for (dataset, s), why in failed.items():
        print(f"data: {dataset} {s} failed: {why}", flush=True)
    return failed
