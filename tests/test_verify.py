"""The verifier finds any change in a published record."""
import csv
import hashlib
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import verify  # noqa: E402

T, H = pd.Timestamp("2027-02-01", tz="UTC"), pd.Timedelta("1h")
NOW = T + pd.Timedelta("9D")
hour = lambda t: f"{t:%Y-%m-%dT%H:%MZ}"  # noqa: E731
time = lambda t: f"{t:%Y-%m-%dT%H:%M:%S.%fZ}"  # noqa: E731


def save(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, rows[0], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


@pytest.fixture
def record(tmp_path):
    """Six hours: the third is missed, the fourth was decided too late, the last one isn't published yet."""
    before, public, later, rows = "0" * 64, [], [], {"compositions": [], "late": []}
    for k in range(6):
        t = T + k * H
        at = time(t + (H if k == 3 else pd.Timedelta("3min")))
        r = {"hour": hour(t), "kind": "missed" if k == 2 else "decision", "recorded": at, "previous": before}
        secret = {"decided": "", "salt": ""} if k == 2 else {"decided": at, "salt": f"{k:064x}"}
        c = [] if k == 2 else [("BTCUSDT", -0.1 / 3), ("AUSDT", 1.5e-5 * k)]
        before = hashlib.sha256(verify.text(r | secret, c).encode()).hexdigest()
        public.append(r | {"fingerprint": before})
        if k < 5:
            later.append({"hour": r["hour"], "kind": r["kind"]} | secret)
            rows["late" if k == 3 else "compositions"] += [(t, *x) for x in c]
    save(tmp_path / "fingerprints/2027-02-01.csv", public)
    save(tmp_path / "revealed/a.csv", later)
    for kind, x in rows.items():
        (tmp_path / kind).mkdir()
        pd.DataFrame(x, columns=["hour", "symbol", "weight"]).to_parquet(tmp_path / kind / "a.parquet", index=False)
    return tmp_path


def problems(folder):
    return " | ".join(verify.check(folder, NOW)[0])


def test_the_text_never_changes():
    r = {"hour": "2027-02-01T05:00Z", "kind": "decision", "recorded": "2027-02-01T05:03:02.000001Z", "previous": "0" * 64,
         "decided": "2027-02-01T05:03:01.784426Z", "salt": "ab" * 32}
    assert verify.text(r, [("ETHUSDT", 0.0123), ("BTCUSDT", -0.05)]) == (
        "forwardtest decision v1\nhour 2027-02-01T05:00Z\nrecorded 2027-02-01T05:03:02.000001Z\nprevious " + "0" * 64
        + "\ndecided 2027-02-01T05:03:01.784426Z\nsalt " + "ab" * 32 + "\nBTCUSDT -0.05\nETHUSDT 0.0123\n")
    assert verify.text(r | {"kind": "missed"}).count("\n") == 4


def test_a_good_record(record):
    bad, s = verify.check(record, NOW)
    assert bad == [] and (s["hours"], s["missed"], s["compositions checked"], s["of them, decided too late to count"], s["not published yet"]) == (6, 1, 4, 1, 1)
    old = pd.DataFrame({"hour": [T - H], "symbol": ["BTCUSDT"], "weight": [.1]})
    old.to_parquet(record / "compositions/backtest.parquet", index=False)
    bad, s = verify.check(record, T + pd.Timedelta("30D"))
    assert bad == [] and s["hours before the record (backtest, without fingerprint)"] == 1 and s["of them, more than two weeks old"] == 1


@pytest.mark.parametrize("change", [lambda c: c.assign(weight=c["weight"] + 1e-17), lambda c: c[1:], lambda c: c.replace("BTCUSDT", "ETHUSDT"),
                                    lambda c: c.assign(hour=c["hour"].replace(T, T + 2 * H)), lambda c: c.assign(hour=c["hour"].replace(T, T + 5 * H))])
def test_a_changed_composition(record, change):
    f = record / "compositions/a.parquet"
    change(pd.read_parquet(f)).to_parquet(f, index=False)
    assert problems(record)


@pytest.mark.parametrize("file, old, new", [
    ("fingerprints/2027-02-01.csv", "missed", "decision"), ("fingerprints/2027-02-01.csv", "T04:03", "T04:02"), ("revealed/a.csv", "T01:03", "T01:02"),
    ("revealed/a.csv", "2027-02-01T02:00Z,missed,,\n", ""), ("revealed/a.csv", "0001\n", "0002\n")])
def test_changed_lines(record, file, old, new):
    f = record / file
    x = f.read_text()
    assert old in x
    f.write_text(x.replace(old, new, 1))
    assert problems(record)


def test_a_hidden_hour_and_a_late_decision_that_counts(record):
    f = record / "fingerprints/2027-02-01.csv"
    lines = f.read_text().splitlines(keepends=True)
    f.write_text("".join(lines[:3] + lines[4:]))
    assert "every hour must have one" in problems(record)
    f.write_text("".join(lines))
    (record / "late/a.parquet").rename(record / "compositions/b.parquet")
    assert "only there" in problems(record)


def test_a_stamp_of_something_else(record):
    (record / "stamps").mkdir()
    (record / "stamps/2027-02-01T00.ots").write_bytes(b"proof" + bytes(32))
    assert "not the stamp" in problems(record)
