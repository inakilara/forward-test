"""One table format per dataset, whichever source it came from.

klines, premium   hourly candles, indexed by OPEN time. A candle is known one hour after its index.
funding           one row per settlement, indexed by settlement time (rounded to the second).
metrics           5-minute open interest and long/short ratios, indexed by the archive's `create_time`.
"""
import io
import json
import zipfile

import pandas as pd

KLINE_RAW = ["open_time", "open", "high", "low", "close", "volume", "close_time", "quote_volume", "trades",
             "taker_buy_volume", "taker_buy_quote_volume", "ignore"]
KLINES = ["open", "high", "low", "close", "volume", "quote_volume", "trades", "taker_buy_volume"]
PREMIUM = ["open", "high", "low", "close"]
# our name -> (archive column, API endpoint, field in its response)
METRICS = {
    "open_interest": ("sum_open_interest", "openInterestHist", "sumOpenInterest"),
    "open_interest_value": ("sum_open_interest_value", "openInterestHist", "sumOpenInterestValue"),
    "toptrader_ls_ratio_positions": ("sum_toptrader_long_short_ratio", "topLongShortPositionRatio", "longShortRatio"),
    "ls_ratio_accounts": ("count_long_short_ratio", "globalLongShortAccountRatio", "longShortRatio"),
}


def _index(frame, ms):
    frame.index = pd.to_datetime(ms.astype("int64"), unit="ms", utc=True).astype("datetime64[ms, UTC]")
    frame.index.name = "time"
    return _tidy(frame)


def _tidy(frame):
    if frame.index.has_duplicates:
        frame = frame[~frame.index.duplicated(keep="last")]
    return frame.sort_index()


def _candles(raw, columns):
    out = raw[columns].astype("float64")
    return _index(out, pd.Index(raw["open_time"]))


def _csv(zipped):
    """The single CSV inside an archive zip. Older files have no header row."""
    with zipfile.ZipFile(io.BytesIO(zipped)) as z:
        (name,) = z.namelist()
        return z.read(name)


def archive_candles(zipped, columns):
    body = _csv(zipped)
    header = 0 if body.startswith(b"open_time") else None
    raw = pd.read_csv(io.BytesIO(body), header=header, names=KLINE_RAW)
    return _candles(raw, columns)


def api_candles(body, columns):
    raw = pd.DataFrame(json.loads(body), columns=KLINE_RAW)
    return _candles(raw, columns)


def archive_funding(zipped):
    raw = pd.read_csv(io.BytesIO(_csv(zipped)))
    out = raw[["last_funding_rate"]].astype("float64").rename(columns={"last_funding_rate": "funding_rate"})
    return _seconds(_index(out, pd.Index(raw["calc_time"])))


def api_funding(body):
    """All symbols in one response: a dict of tables."""
    raw = pd.DataFrame(json.loads(body), columns=["symbol", "fundingTime", "fundingRate"])
    return {s: _seconds(_index(g[["fundingRate"]].astype("float64").rename(columns={"fundingRate": "funding_rate"}),
                               pd.Index(g["fundingTime"]))) for s, g in raw.groupby("symbol")}


def _seconds(frame):
    """Settlements are stamped a few milliseconds late, by a different amount in each source."""
    frame.index = frame.index.round("1s")
    return _tidy(frame)


def archive_metrics(zipped):
    raw = pd.read_csv(io.BytesIO(_csv(zipped)))
    out = raw[[column for column, _, _ in METRICS.values()]].astype("float64").set_axis(list(METRICS), axis=1)
    out.index = pd.to_datetime(raw["create_time"], utc=True).astype("datetime64[ms, UTC]")
    out.index.name = "time"
    return _tidy(out.where(out > 0))                # the archive writes 0 where the API leaves the row out


def api_metrics(bodies):
    """`bodies`: endpoint -> response."""
    columns = []
    for name, (_, endpoint, field) in METRICS.items():
        raw = pd.DataFrame(json.loads(bodies[endpoint]), columns=["timestamp", field])
        columns.append(_index(raw[[field]].astype("float64"), pd.Index(raw["timestamp"]))[field].rename(name))
    out = pd.concat(columns, axis=1).sort_index()
    return out.where(out > 0)


def hourly_metrics(five_minutes):
    """Last row stamped in (h, h + 1], indexed by h. Like a candle, it is known one hour after its index."""
    hours = (five_minutes.index - pd.Timedelta("1ms")).floor("h")
    out = five_minutes.groupby(hours).last()
    out.index.name = "time"
    return out
