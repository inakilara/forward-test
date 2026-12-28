import io
import json
import zipfile

import pandas as pd
import pytest
import requests

from forwardtest.data import archive, history, live, tables
from forwardtest.data.compare import differences

T0 = 1_798_070_400_000                              # 2026-12-24 00:00 UTC


def zipped(text):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("x.csv", text)
    return b.getvalue()


def kline(i, close="2.5"):
    t = T0 + i * live.HOUR
    return [t, "1.0", "3.0", "0.5", close, "10", t + live.HOUR - 1, "25", 7, "4", "9", "0"]


def test_archive_and_api_candles_give_the_same_table():
    rows = [kline(0), kline(1, "0.1")]
    body = "\n".join(",".join(map(str, r)) for r in rows)
    api = tables.api_candles(json.dumps(rows), tables.KLINES)
    for text in (body, ",".join(tables.KLINE_RAW) + "\n" + body):          # old files have no header
        pd.testing.assert_frame_equal(tables.archive_candles(zipped(text), tables.KLINES), api)
    assert api.index[0] == pd.Timestamp("2026-12-24", tz="UTC") and api["close"].iloc[1] == 0.1


def test_funding_times_agree_despite_different_milliseconds():
    a = tables.archive_funding(zipped(f"calc_time,funding_interval_hours,last_funding_rate\n{T0 + 3},8,0.0001"))
    b = tables.api_funding(json.dumps([{"symbol": "X", "fundingTime": T0 + 1, "fundingRate": "0.00010000"}]))["X"]
    pd.testing.assert_frame_equal(a, b)


def test_archive_metrics_are_sorted():
    head = "create_time,symbol," + ",".join(c for c, _, _ in tables.METRICS.values())
    t = tables.archive_metrics(zipped(f"{head}\n2026-12-24 00:05:00,X,2,2,2,2\n2026-12-24 00:00:00,X,1,1,1,1"))
    assert t.index.is_monotonic_increasing and t["open_interest"].tolist() == [1, 2]


def test_zero_metrics_are_missing_in_both_sources():
    head = "create_time,symbol," + ",".join(c for c, _, _ in tables.METRICS.values())
    a = tables.archive_metrics(zipped(f"{head}\n2026-12-24 00:00:00,X,0,0,3,4"))
    ratio = lambda v: json.dumps([{"timestamp": T0, "longShortRatio": v}])
    b = tables.api_metrics({"openInterestHist": "[]", "topLongShortPositionRatio": ratio("3"),
                            "globalLongShortAccountRatio": ratio("4")})
    d = differences(a, b)
    assert d["rows"] == 1 and not d["cells"]


def test_empty_responses_give_empty_tables():
    assert tables.api_candles("[]", tables.KLINES).empty
    assert tables.api_metrics({e: "[]" for e in live.RATIOS}).empty
    assert tables.api_funding("[]") == {}


def test_differences_finds_values_and_missing_rows():
    a = tables.api_candles(json.dumps([kline(0), kline(1), kline(2)]), tables.KLINES)
    b = tables.api_candles(json.dumps([kline(1, "2.6"), kline(2), kline(3)]), tables.KLINES)
    d = differences(a, b)
    assert d["rows"] == 2 and len(d["only_archive"]) == len(d["only_live"]) == 1 and list(d["cells"]) == ["close"]


def test_ratio_rounding_is_allowed_but_no_more():
    index = pd.DatetimeIndex(["2026-12-24"], tz="UTC")
    a = pd.DataFrame({"toptrader_ls_ratio_positions": [1.97604]}, index)
    assert not differences(a, a.round(4))["cells"]
    assert differences(a, a + 0.0002)["cells"]


def test_budget_never_exceeds_its_window():
    now, taken = [0.0], []
    b = live.Budget(5, 60, clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))
    for _ in range(23):
        b.take()
        taken.append(now[0])
    assert max(sum(t <= x < t + 60 for x in taken) for t in taken) == 5


def test_universe_keeps_only_trading_crypto_perpetuals():
    ok = dict(symbol="A", contractType="PERPETUAL", quoteAsset="USDT", underlyingType="COIN", status="TRADING")
    bad = [ok | {"symbol": "B", **x} for x in ({"contractType": "TRADIFI_PERPETUAL"}, {"quoteAsset": "USDC"},
                                               {"underlyingType": "EQUITY"}, {"status": "SETTLING"})]
    assert live.universe({"symbols": [ok, *bad]}) == ["A"]


class Response:
    def __init__(self, body, url="u"):
        self.content, self.url = json.dumps(body).encode(), url


class FakeClient:
    """Two coins, eleven hundred settlements, and one endpoint that fails for one coin."""

    def __init__(self):
        self.funding = [{"symbol": f"S{i % 550}", "fundingTime": T0 + (i // 550) * live.HOUR, "fundingRate": "0.1"}
                        for i in range(1100)]

    def get(self, path, cost=1, **p):
        if path.endswith("exchangeInfo"):
            return Response({"symbols": [dict(symbol=s, contractType="PERPETUAL", quoteAsset="USDT",
                                              underlyingType="COIN", status="TRADING") for s in ("A", "B")]})
        if path.endswith("fundingRate"):
            return Response([r for r in self.funding if p["startTime"] <= r["fundingTime"] <= p["endTime"]][:1000])
        if path.startswith("/futures/data"):
            if p["symbol"] == "B":
                raise requests.ConnectionError("down")
            return Response([{"timestamp": T0, "sumOpenInterest": "1", "sumOpenInterestValue": "2",
                              "longShortRatio": "3"}])
        return Response([kline(0), kline(1)])


def test_snapshot_keeps_raw_responses_and_records_failures(tmp_path):
    path = tmp_path / "s.zip"
    failed = live.snapshot(path, T0, T0 + 2 * live.HOUR, FakeClient())
    s = live.Snapshot(path)
    assert s.verify() and s.symbols == ["A", "B"] and len(failed) == len(live.RATIOS)
    assert len(s.candles("klines", "A")) == 2 and len(s.metrics("A")) == 1 and s.metrics("B") is None
    assert sum(map(len, s.funding().values())) == 1100                     # nothing lost or doubled between pages
    with pytest.raises(FileExistsError):
        live.snapshot(path, T0, T0 + live.HOUR, FakeClient())


def test_a_settlement_at_the_end_is_not_lost_by_a_few_milliseconds(tmp_path):
    client = FakeClient()
    client.funding = [{"symbol": s, "fundingTime": T0 + live.HOUR + late, "fundingRate": "0.1"}
                      for s, late in (("A", 0), ("B", 1), ("C", 15), ("D", live.HOUR))]
    live.snapshot(tmp_path / "s.zip", T0, T0 + live.HOUR, client)
    got = live.Snapshot(tmp_path / "s.zip").funding()
    end = tables.pd.Timestamp(T0 + live.HOUR, unit="ms", tz="UTC")
    assert set(got) == {"A", "B", "C"} and all(list(t.index) == [end] for t in got.values())


def test_open_interest_can_be_asked_for_fewer_symbols_and_from_earlier(tmp_path):
    class Client(FakeClient):
        def get(self, path, cost=1, **p):
            if path.startswith("/futures/data"):
                asked.add((p["symbol"], p["startTime"]))
            return super().get(path, cost, **p)

    asked, early = set(), T0 - 30 * live.HOUR
    failed = live.snapshot(tmp_path / "s.zip", T0, T0 + live.HOUR, Client(), metrics=lambda s: {s[0]: early})
    s = live.Snapshot(tmp_path / "s.zip")
    assert failed == [] and asked == {("A", early)} and s.manifest["metrics"] == {"A": early}
    assert s.metrics("B") is None and s.candles("klines", "B") is not None       # candles still come for every symbol
    with pytest.raises(ValueError):
        live.snapshot(tmp_path / "t.zip", T0, T0 + live.HOUR, Client(), metrics=lambda s: {"A": T0 - 41 * live.HOUR})


def test_archive_rejects_a_damaged_file(tmp_path):
    class Session:
        def get(self, url, params, timeout):
            r = requests.Response()
            r.status_code, r._content = 200, b"0" * 64 if url.endswith("CHECKSUM") else b"damaged"
            return r

    with pytest.raises(archive.ChecksumError):
        archive.fetch(archive.key("klines", "BTCUSDT", "2026-11"), tmp_path, Session())
    assert not list(tmp_path.rglob("*.*"))


def test_archive_keys():
    assert archive.key("metrics", "X", "2026-12-24").endswith("daily/metrics/X/X-metrics-2026-12-24.zip")
    with pytest.raises(ValueError):
        archive.key("funding", "X", "2026-12-24")


def test_archive_listing_survives_a_timeout(monkeypatch):
    monkeypatch.setattr(archive.time, "sleep", lambda s: None)
    page = (f'<L xmlns="{archive.NS[1:-1]}"><IsTruncated>false</IsTruncated><Contents><Key>'
            + archive.key("klines", "X", "2026-11") + "</Key></Contents></L>")

    class Session:
        calls = 0

        def get(self, url, params, timeout):
            self.calls += 1
            if self.calls < 3:
                raise requests.Timeout
            r = requests.Response()
            r.status_code, r._content = 200, page.encode()
            return r

    assert archive.periods("klines", "X", "monthly", Session()) == ["2026-11"]


def test_hourly_metrics_use_nothing_stamped_after_the_hour():
    index = pd.DatetimeIndex(["2026-12-24 00:05", "2026-12-24 01:00", "2026-12-24 01:05"], tz="UTC")
    t = tables.hourly_metrics(pd.DataFrame({"open_interest": [1.0, 2.0, 3.0]}, index))
    assert t["open_interest"].tolist() == [2, 3] and [i.hour for i in t.index] == [0, 1]


def day_file(store, period, rows):
    path = store / archive.key("klines", "X", period)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(zipped("\n".join(",".join(map(str, kline(i))) for i in rows)))


def test_build_fills_holes_in_monthly_files_from_daily_ones(tmp_path):
    day_file(tmp_path, "2026-12", [*range(24), *range(48, 72)])             # 25 December is missing
    day_file(tmp_path, "2026-12-25", range(24, 48))

    class Offline:
        def get(self, url, **_):
            raise AssertionError(f"unexpected download: {url}")

    t = history.build("klines", "X", ["2026-12"], tmp_path, Offline())
    assert len(t) == 72 and t.index.is_monotonic_increasing
    pd.testing.assert_frame_equal(history.load("klines", "X", tmp_path), t, check_freq=False)


def test_build_never_writes_through_a_link(tmp_path):
    day_file(tmp_path, "2026-12", range(24))
    shared = tmp_path / "shared.parquet"
    shared.write_bytes(b"someone else's")
    path = history.path("klines", "X", tmp_path)
    path.parent.mkdir(parents=True)
    path.symlink_to(shared)
    with pytest.raises(FileExistsError):
        history.build("klines", "X", ["2026-12"], tmp_path)
    assert shared.read_bytes() == b"someone else's"
