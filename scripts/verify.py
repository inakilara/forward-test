"""Checks the live record from its published files only: python scripts/verify.py [FOLDER]     (default: record)

    1. the chain is whole: one entry for every hour, each with the fingerprint of the one before
    2. every published composition gives the fingerprint that was public when it was decided
    3. nothing is left out: every hour is either published, missed, or still waiting for its week

It needs only pandas and pyarrow, and nothing from this repo. What is hashed is described in docs/FINGERPRINTS.md. The dates of
the fingerprints are proven elsewhere: see the same page.
"""
import csv
import hashlib
import sys
from pathlib import Path

import pandas as pd

HOUR, WEEK = pd.Timedelta("1h"), pd.Timedelta("7D")


def text(r, rows=()):
    """What is hashed for one hour. `rows`: the (symbol, weight) of its composition."""
    lines = [f"forwardtest {r['kind']} v1", f"hour {r['hour']}", f"recorded {r['recorded']}", f"previous {r['previous']}"]
    if r["kind"] == "decision":
        lines += [f"decided {r['decided']}", f"salt {r['salt']}", *(f"{s} {float(w) + 0.0!r}" for s, w in sorted(rows))]
    return "\n".join(lines) + "\n"


def table(folder):
    """The rows of all the csv files of a folder, in order."""
    out = []
    for f in sorted(folder.glob("*.csv")):
        with open(f, encoding="utf-8", newline="") as x:
            out += csv.DictReader(x)
    return out


def compositions(folder):
    """{hour: [(symbol, weight)]} of all the parquet files of a folder."""
    out = {}
    for f in sorted(folder.glob("*.parquet")):
        c = pd.read_parquet(f)
        for h, s, w in zip(pd.to_datetime(c["hour"], utc=True), c["symbol"], c["weight"], strict=True):
            out.setdefault(f"{h:%Y-%m-%dT%H:%MZ}", []).append((s, w))
    return out


def check(folder, now=None):
    """(problems, summary) of a published record."""
    folder, now = Path(folder), now or pd.Timestamp.now("UTC")
    entries, revealed = table(folder / "fingerprints"), table(folder / "revealed")
    if not entries:
        return ["no fingerprints"], {}
    bad, before = [], "0" * 64
    hours = [f"{h:%Y-%m-%dT%H:%MZ}" for h in pd.date_range(entries[0]["hour"], periods=len(entries), freq="h")]
    for r, h in zip(entries, hours, strict=True):
        if r["hour"] != h:
            bad.append(f"{h}: the next entry is {r['hour']}, and every hour must have one")
            break
        if r["kind"] not in ("decision", "missed"):
            bad.append(f"{h}: unknown kind {r['kind']}")
        if r["previous"] != before:
            bad.append(f"{h}: it doesn't have the fingerprint of the hour before")
        if r["kind"] == "missed" and hashlib.sha256(text(r).encode()).hexdigest() != r["fingerprint"]:
            bad.append(f"{h}: the missed hour doesn't give its fingerprint")
        before = r["fingerprint"]
    if [r["hour"] for r in revealed] != [r["hour"] for r in entries[:len(revealed)]]:
        bad.append("revealed: it must have every hour once, in order and from the first one")
    in_time, late = compositions(folder / "compositions"), compositions(folder / "late")
    known, n_late, after = {r["hour"]: r for r in entries}, 0, 0
    for r in revealed:
        h, e = r["hour"], known.get(r["hour"])
        if e is None:
            continue
        a, b = in_time.pop(h, None), late.pop(h, None)
        if r["kind"] != e["kind"]:
            bad.append(f"{h}: {e['kind']} at first and {r['kind']} later")
        elif r["kind"] == "missed":
            if a or b:
                bad.append(f"{h}: a missed hour with a composition")
        else:
            is_late = pd.Timestamp(r["decided"]) >= pd.Timestamp(h) + HOUR
            n_late, after = n_late + is_late, after + (pd.Timestamp(e["recorded"]) >= pd.Timestamp(h) + HOUR)
            rows, other = (b, a) if is_late else (a, b)
            if other or not rows:
                bad.append(f"{h}: its composition must be in `{'late' if is_late else 'compositions'}`, and only there")
            elif hashlib.sha256(text(e | r, rows).encode()).hexdigest() != e["fingerprint"]:
                bad.append(f"{h}: the composition doesn't give its fingerprint")
    stamps = sorted((folder / "stamps").glob("*.ots"))
    for f in stamps:
        r = known.get(f"{f.stem}:00Z")
        if r is None or bytes.fromhex(r["fingerprint"]) not in f.read_bytes():
            bad.append(f"{f.name}: not the stamp of its hour")
    first = entries[0]["hour"]
    bad += [f"{h}: a composition that wasn't revealed" for h in sorted({*in_time, *late}) if h >= first]
    waiting = entries[len(revealed):]
    due = [r["hour"] for r in waiting if pd.Timestamp(r["hour"]) <= now - 2 * WEEK]
    return bad, {"first hour": first, "last hour": entries[-1]["hour"], "hours": len(entries),
                 "missed": sum(r["kind"] == "missed" for r in entries), "compositions checked": sum(r["kind"] == "decision" for r in revealed),
                 "of them, decided too late to count": n_late, "of them, fingerprint made after the fill": after,
                 "stamps (their dates are not checked here)": len(stamps), "not published yet": len(waiting), "of them, more than two weeks old": len(due),
                 "hours before the record (backtest, without fingerprint)": sum(h < first for h in in_time)}


if __name__ == "__main__":
    problems, summary = check(sys.argv[1] if len(sys.argv) > 1 else "record")
    for k, v in summary.items():
        print(f"{k}: {v}")
    print("\n".join(problems[:50]) if problems else "Everything matches.")
    sys.exit(bool(problems))
