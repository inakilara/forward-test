"""The steps together, on made-up data: no downloads."""
import json

import numpy as np
import pandas as pd
import pytest

from forwardtest import pipeline
from forwardtest.data import history, step
from forwardtest.fund import compositions

T = pd.date_range("2026-01-01", periods=24 * 12, freq="h", tz="UTC")
SETTINGS = """
[data]
dir = "data"
first = "2026-01-04"
last = "2026-01-11"
[fund]
module = "forwardtest.fund.example"
symbols = ["AUSDT", "BUSDT", "CUSDT"]
lookback_days = 2
names_a_side = 1
gross = 0.5
[accounting]
equity = 1.0
costs_bp = [4, 8]
[output]
dir = "output"
"""


@pytest.fixture
def folder(tmp_path):
    rng = np.random.default_rng(0)
    for s, drift in (("AUSDT", .002), ("BUSDT", 0), ("CUSDT", -.002)):
        close = 100 * np.exp((drift + rng.normal(0, .001, len(T))).cumsum())
        k = pd.DataFrame({c: close for c in history.COLUMNS["klines"]}).assign(date=T)
        f = pd.DataFrame({"date": T[::8], "funding_rate": 1e-4})
        for dataset, t in (("klines", k), ("funding", f)):
            p = history.path(dataset, s, tmp_path / "data")
            p.parent.mkdir(parents=True, exist_ok=True)
            t.to_parquet(p, index=False)
    (tmp_path / "config.toml").write_text(SETTINGS)
    return tmp_path


def run(folder, *more):
    pipeline.main(["--config", str(folder / "config.toml"), "--step", "fund", "--step", "accounting", "--step", "report", *more])


def test_example_fund_from_start_to_report(folder):
    run(folder)
    c = compositions.read(folder / "output/2_fund/compositions.parquet")
    assert c["hour"].nunique() == 24 * 7 + 1 and set(c["symbol"]) == {"AUSDT", "CUSDT"}
    assert (c.loc[c["symbol"] == "AUSDT", "weight"] == .25).all()  # it buys the one that rises and shorts the one that falls
    s = json.loads((folder / "output/4_report/summary.json").read_text())
    assert s["live_from"] is None and "live" not in s  # without a date, nothing is called live
    s = s["backtest"]
    assert s["days"] == 6 and s["missed_decisions"] == 0 and s["sharpe"] > s["sharpe_8bp"] > 0
    assert s["from_funding"] == pytest.approx(0, abs=1e-4)  # long and short of the same size
    assert (folder / "output/4_report/tearsheet.html").stat().st_size > 1e4


def test_an_audit_gives_the_same_result_as_the_fund(folder):
    run(folder)
    run(folder, "--compositions", str(folder / "output/2_fund/compositions.parquet"), "--output", str(folder / "audit"))
    for f in ("daily.csv", "hourly.parquet", "coins.parquet"):
        assert (folder / "audit/3_accounting" / f).read_bytes() == (folder / "output/3_accounting" / f).read_bytes()


def test_the_report_separates_backtest_and_live(folder):
    run(folder, "--live-from", "2026-01-08")
    s = json.loads((folder / "output/4_report/summary.json").read_text())
    d = pd.read_csv(folder / "output/3_accounting/daily.csv", index_col="day", parse_dates=True)
    assert (s["backtest"]["last_day"], s["live"]["first_day"]) == ("2026-01-07", "2026-01-08")
    for name, r in (("backtest", d["return"][:"2026-01-07"]), ("live", d["return"]["2026-01-08":])):
        assert s[name]["days"] == len(r) and s[name]["return"] == pytest.approx((1 + r).prod() - 1)
        assert s[name]["sharpe"] == pytest.approx(r.mean() / r.std() * 365**.5)
    page = (folder / "output/4_report/tearsheet.html").read_text()
    assert "By month, live" in page and "By month, backtest" in page and page.index("Live: ") < page.index("Backtest: ")
    assert s["backtest"]["decisions"] + s["live"]["decisions"] == len(pd.read_parquet(folder / "output/3_accounting/hourly.parquet"))
    run(folder)
    assert "By month, live" not in (folder / "output/4_report/tearsheet.html").read_text()


@pytest.mark.parametrize("day", ["2026-01-10", "2027-01-01", "2020-01-01"])
def test_live_with_one_day_none_or_all(folder, day):
    run(folder, "--live-from", day)
    s = json.loads((folder / "output/4_report/summary.json").read_text())
    assert [s[k]["days"] for k in ("backtest", "live") if k in s] == {"2026-01-10": [5, 1], "2027-01-01": [6], "2020-01-01": [6]}[day]


def test_weekly_files_in_a_folder_are_the_same_as_one_file(folder):
    run(folder)
    c = compositions.read(folder / "output/2_fund/compositions.parquet")
    cut = pd.Timestamp("2026-01-08", tz="UTC")
    compositions.write(c[c["hour"] < cut], folder / "record/backtest.parquet")
    compositions.write(c[c["hour"] >= cut], folder / "record/2026-01-08.parquet")
    run(folder, "--compositions", str(folder / "record"), "--output", str(folder / "audit"))
    assert (folder / "audit/3_accounting/daily.csv").read_bytes() == (folder / "output/3_accounting/daily.csv").read_bytes()
    compositions.write(c[c["hour"] >= cut - pd.Timedelta("1h")], folder / "record/again.parquet")
    with pytest.raises(ValueError, match="two files"):
        compositions.read(folder / "record")


def test_a_decision_uses_nothing_later(folder):
    from forwardtest.fund import example
    c = pipeline.settings(folder / "config.toml")
    first, cut = pd.Timestamp("2026-01-04", tz="UTC"), pd.Timestamp("2026-01-08 05:00", tz="UTC")
    before = example.decide(folder / "data", first, cut, c["fund"])
    for s in c["fund"]["symbols"]:  # candles that end after the cut are changed
        p = history.path("klines", s, folder / "data")
        k = pd.read_parquet(p)
        k.loc[k["date"] >= cut, "close"] *= 9 if s == "CUSDT" else .1
        k.to_parquet(p, index=False)
    pd.testing.assert_frame_equal(before, example.decide(folder / "data", first, cut, c["fund"]))


def test_accounting_parts_add_up(folder):
    run(folder)
    h = pd.read_parquet(folder / "output/3_accounting/hourly.parquet")
    k = pd.read_parquet(folder / "output/3_accounting/coins.parquet")
    d = pd.read_csv(folder / "output/3_accounting/daily.csv", index_col="day", parse_dates=True)
    assert h["equity"].iloc[-1] == pytest.approx(1 + h["price"].sum() + h["funding"].sum() - h["cost"].sum(), rel=1e-12)
    assert k[["price", "funding", "cost"]].sum().tolist() == pytest.approx(h[["price", "funding", "cost"]].sum().tolist(), rel=1e-9)
    assert (d["return"] - d["price"] - d["funding"] - d["cost"]).abs().max() < 1e-3  # apart from compounding inside the day


def test_compositions_go_from_wide_to_file_and_back(tmp_path):
    w = pd.DataFrame({"A": [.1, 0, np.nan, .2], "B": [-.1, 0, np.nan, np.nan]}, T[:4])
    c = compositions.from_wide(w)
    assert c["symbol"].tolist() == ["A", "B", "CASH", "A"]  # the third hour is missing
    digest = compositions.write(c, tmp_path / "c.parquet")
    back = compositions.to_wide(compositions.read(tmp_path / "c.parquet"))
    assert len(digest) == 64 and back["A"].tolist() == [.1, 0, .2] and back["B"].tolist() == [-.1, 0, 0]
    c.to_csv(tmp_path / "c.csv", index=False)
    pd.testing.assert_frame_equal(compositions.read(tmp_path / "c.csv"), c)


@pytest.mark.parametrize("rows, wrong", [
    ([("2026-01-01 00:30", "A", .1)], "full hours"), ([("2026-01-01", "A", .1)] * 2, "twice"), ([("2026-01-01", "A", np.inf)], "finite"),
    ([("2026-01-01", "A", .7), ("2026-01-01", "B", -.7)], "gross"), ([("2026-01-01", "CASH", .1)], "CASH")])
def test_wrong_compositions_are_refused(rows, wrong):
    with pytest.raises(ValueError, match=wrong):
        compositions.check(pd.DataFrame(rows, columns=compositions.COLUMNS))


def test_the_data_step_asks_for_whole_months_and_then_days(monkeypatch):
    have = {"monthly": ["2025-12", "2026-01", "2026-02"], "daily": ["2026-02-28", "2026-03-01", "2026-03-02", "2026-03-03"]}
    monkeypatch.setattr(step.archive, "periods", lambda dataset, symbol, span, session=None: have[span])
    got = step._files("klines", "A", pd.Timestamp("2026-01-15"), pd.Timestamp("2026-03-02"), None)
    assert got == ["2026-01", "2026-02", "2026-03-01", "2026-03-02"]
    assert step._files("funding", "A", pd.Timestamp("2026-01-15"), pd.Timestamp("2026-03-02"), None) == ["2026-01", "2026-02"]
