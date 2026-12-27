"""Save a live snapshot of the last closed hours.   usage: python scripts/snapshot.py DATA_DIR [HOURS=24] [END_UTC]"""
import sys
import time
from pathlib import Path

import pandas as pd

from forwardtest.data import live

if __name__ == "__main__":
    store, hours = Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 24
    end = pd.Timestamp(sys.argv[3], tz="UTC") if len(sys.argv) > 3 else pd.Timestamp.now("UTC").floor("h")
    ms = int(end.timestamp() * 1000)
    path = store / "live" / f"{end:%Y-%m-%d}" / f"{end:%Y-%m-%dT%H}Z_{hours}h.zip"
    began = time.monotonic()
    failed = live.snapshot(path, ms - hours * live.HOUR, ms)
    snap = live.Snapshot(path)
    print(f"{path}: {len(snap.symbols)} symbols, {len(snap.manifest['responses'])} responses, {len(failed)} failed, "
          f"{path.stat().st_size / 1e6:.1f} MB, {time.monotonic() - began:.0f} s, hashes ok: {snap.verify()}")
