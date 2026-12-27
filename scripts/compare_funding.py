"""Compare one month of funding from the API with the archive.   usage: python scripts/compare_funding.py DATA_DIR 2026-11"""
import sys
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from forwardtest.data import archive, live
from forwardtest.data.compare import differences

if __name__ == "__main__":
    store, month = sys.argv[1:]
    start = pd.Timestamp(month, tz="UTC")
    end = start + pd.offsets.MonthBegin(1)
    got = live.funding_history(int(start.timestamp() * 1000), int(end.timestamp() * 1000) - 1)
    symbols = [s for s in archive.symbols("funding") if s.endswith("USDT")]
    with ThreadPoolExecutor(24) as pool:
        want = dict(zip(symbols, pool.map(lambda s: archive.load("funding", s, month, store), symbols), strict=True))
    want = {s: t for s, t in want.items() if t is not None}
    both = sorted(want.keys() & got.keys())
    diff = {s: differences(want[s], got[s]) for s in both}
    bad = {s: d for s, d in diff.items() if d["only_archive"] or d["only_live"] or d["cells"]}
    print(f"{month}: identical {len(both) - len(bad)} symbols, {sum(d['rows'] for d in diff.values()):,} settlements | "
          f"different {len(bad)}")
    print("only in archive:", sorted(want.keys() - got.keys()))
    print("only in API:", sorted(s for s in got.keys() - want.keys() if s.endswith("USDT")))
    for s, d in list(bad.items())[:10]:
        print(s, {k: (v if k == "rows" else dict(v) if k == "cells" else v[:4]) for k, v in d.items()})
