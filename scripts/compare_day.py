"""Compare a saved 24-hour snapshot with the archive, for every symbol.

usage: python scripts/compare_day.py DATA_DIR SNAPSHOT.zip REPORT.json
"""
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests

from forwardtest.data import archive, live
from forwardtest.data.compare import differences

LOCAL = threading.local()


def session():
    if not hasattr(LOCAL, "s"):
        LOCAL.s = requests.Session()
    return LOCAL.s


def run(store, path):
    snap = live.Snapshot(path)
    start = pd.Timestamp(snap.manifest["start"], unit="ms", tz="UTC")
    if start != start.floor("D") or snap.manifest["end"] - snap.manifest["start"] != 24 * live.HOUR:
        raise SystemExit("the snapshot must cover one full UTC day")
    last = start + pd.Timedelta("1D") - pd.Timedelta("1ms")

    def one(job):                                   # sequential reads of the zip, parallel downloads
        dataset, s, got = job
        return dataset, s, got, archive.load(dataset, s, f"{start:%Y-%m-%d}", store, session())

    jobs = [(d, s, snap.metrics(s) if d == "metrics" else snap.candles(d, s))
            for d in ("klines", "premium", "metrics") for s in snap.symbols]
    report = {}
    with ThreadPoolExecutor(24) as pool:
        for dataset, s, got, want in pool.map(one, jobs):
            r = report.setdefault(dataset, {"identical": 0, "rows": 0, "not_in_archive": [], "not_in_live": [],
                                            "different": {}})
            if want is None or got is None:
                if want is None:
                    r["not_in_archive"].append(s)
                if got is None:
                    r["not_in_live"].append(s)
                continue
            d = differences(want.loc[start:last], got.loc[start:last])
            r["rows"] += d["rows"]
            if d["only_archive"] or d["only_live"] or d["cells"]:
                r["different"][s] = d
            else:
                r["identical"] += 1
    return report


if __name__ == "__main__":
    report = run(sys.argv[1], sys.argv[2])
    Path(sys.argv[3]).write_text(json.dumps(report, indent=1))
    for dataset, r in report.items():
        print(f"{dataset:8} identical {r['identical']} symbols, {r['rows']:,} rows | different {len(r['different'])} | "
              f"not in archive {len(r['not_in_archive'])} | not in live {len(r['not_in_live'])}")
