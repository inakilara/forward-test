"""Live download from Binance's public futures API. No key is needed or accepted.

A snapshot is one zip with every response exactly as received, plus `manifest.json` (URL, arrival time and hash of
each). Tables are always built from the saved snapshot, so what was known at the time can be rebuilt later.
"""
import hashlib
import json
import threading
import time
import zipfile
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import requests

from . import tables

API = "https://fapi.binance.com"
RATIOS = sorted({endpoint for _, endpoint, _ in tables.METRICS.values()})
HOUR = 3_600_000


class Banned(Exception):
    """HTTP 418: the address is blocked for a while. Carrying on would make it longer."""


class Budget:
    """At most `limit` units in any `seconds`-long window, across threads."""

    def __init__(self, limit, seconds, clock=time.monotonic, sleep=time.sleep):
        self.limit, self.seconds, self.clock, self.sleep = limit, seconds, clock, sleep
        self.spent, self.total, self.lock = deque(), 0, threading.Lock()

    def take(self, cost=1):
        with self.lock:                             # waiting inside the lock keeps the callers in order
            while True:
                now = self.clock()
                while self.spent and now - self.spent[0][0] >= self.seconds:
                    self.total -= self.spent.popleft()[1]
                if self.total + cost <= self.limit:
                    self.spent.append((now, cost))
                    self.total += cost
                    return
                self.sleep(self.seconds - (now - self.spent[0][0]) + 0.01)


class Client:
    """Limits are Binance's own with a margin; see docs/binance_endpoints.md."""

    def __init__(self, tries=4):
        self.weight = Budget(2000, 60)              # /fapi/v1: 2,400 a minute
        self.stats = Budget(900, 300)               # /futures/data: 1,000 requests in 5 minutes
        self.funding = Budget(80, 300)              # fundingRate with limit > 200: 100 in 5 minutes
        self.tries, self.local = tries, threading.local()

    def get(self, path, cost=1, **params):
        if not hasattr(self.local, "session"):
            self.local.session = requests.Session()
        budget = self.stats if path.startswith("/futures/data") else \
            self.funding if path.endswith("/fundingRate") else self.weight
        for attempt in range(self.tries):
            budget.take(cost)
            wait = 2 ** attempt
            try:
                r = self.local.session.get(API + path, params=params, timeout=20)
            except (requests.ConnectionError, requests.Timeout):
                if attempt == self.tries - 1:
                    raise
            else:
                if r.status_code == 418:
                    raise Banned(r.headers.get("Retry-After", "?"))
                if r.status_code != 429 and r.status_code < 500 or attempt == self.tries - 1:
                    r.raise_for_status()
                    return r
                wait = max(wait, int(r.headers.get("Retry-After", 0)))
            time.sleep(wait)


def universe(exchange_info):
    """Crypto perpetuals quoted in USDT that are trading. Stocks, commodities and indices are left out."""
    return sorted(s["symbol"] for s in exchange_info["symbols"]
                  if s["contractType"] == "PERPETUAL" and s["quoteAsset"] == "USDT"
                  and s["underlyingType"] == "COIN" and s["status"] == "TRADING")


def candle_weight(limit):
    return 1 if limit < 100 else 2 if limit < 500 else 5 if limit <= 1000 else 10


def snapshot(path, start, end, client=None, only=None, workers=16, metrics=None):
    """Save everything between two times (ms, end not included) to `path`. Returns the list of failed requests.

    Candles that open in [start, end), and funding and metrics stamped in [start, end]. One request per symbol and
    endpoint, so at most 1,500 candles and 500 five-minute rows (41 hours).

    Open interest and ratios have the tightest limit. `metrics(symbols)` may return {symbol: from when (ms)} to ask for
    fewer symbols, or for rows older than `start` that weren't asked for before. The default is all, from `start`.
    """
    client = client or Client()
    path = Path(path)
    if path.exists():
        raise FileExistsError(path)
    hours = (end - start) // HOUR
    if not 0 < hours <= 41:
        raise ValueError("a snapshot covers 1 to 41 hours")
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    manifest, failed, lock = [], [], threading.Lock()

    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
        def save(name, path_, cost=1, **params):
            try:
                r = client.get(path_, cost, **params)
            except Banned:
                raise
            except requests.RequestException as e:
                with lock:
                    failed.append({"name": name, "error": repr(e)})
                return None
            entry = {"name": name, "url": r.url, "received": datetime.now(UTC).isoformat(),
                     "sha256": hashlib.sha256(r.content).hexdigest()}
            with lock:
                z.writestr(name, r.content)
                manifest.append(entry)
            return r.content

        info = save("exchangeInfo.json", "/fapi/v1/exchangeInfo")
        if info is None:
            raise RuntimeError(f"no exchangeInfo: {failed}")
        symbols = universe(json.loads(info))
        if only is not None:
            symbols = [s for s in symbols if s in only]
        since = dict.fromkeys(symbols, start) if metrics is None else metrics(symbols)
        if any(not 0 <= end - t <= 41 * HOUR for t in since.values()):
            raise ValueError("open interest and ratios cover at most 41 hours")

        def candles(job):
            folder, endpoint, s = job
            save(f"{folder}/{s}.json", f"/fapi/v1/{endpoint}", candle_weight(hours), symbol=s, interval="1h",
                 startTime=start, endTime=end - 1, limit=hours)

        def ratio(job):
            endpoint, s = job
            save(f"metrics/{endpoint}/{s}.json", f"/futures/data/{endpoint}", symbol=s, period="5m", startTime=since[s],
                 endTime=end, limit=500)

        with ThreadPoolExecutor(workers) as pool:
            jobs = [("klines", "klines", s) for s in symbols] + [("premium", "premiumIndexKlines", s) for s in symbols]
            first = pool.map(candles, jobs)
            second = pool.map(ratio, [(e, s) for s in since for e in RATIOS])
            _funding(save, start, end)
            list(first), list(second)
        z.writestr("manifest.json", json.dumps(
            {"start": start, "end": end, "symbols": symbols, "metrics": since,
             "responses": sorted(manifest, key=lambda m: m["name"]), "failed": failed}, indent=1))
    part.replace(path)
    return failed


def _funding(save, start, end, **only):
    """All symbols at once, 1,000 rows a page. The next page starts at the last time seen, because a page can end in
    the middle of a settlement; the repeated rows are dropped when the table is built.

    A settlement is stamped up to a few milliseconds after its hour, so it asks for one second more than `end`."""
    end += 1000
    page = 0
    while True:
        body = save(f"funding/{page:05d}.json", "/fapi/v1/fundingRate", startTime=start, endTime=end, limit=1000, **only)
        rows = json.loads(body) if body else []
        if len(rows) < 1000:
            return
        last = max(r["fundingTime"] for r in rows)
        if last == start:
            raise RuntimeError("more than 1,000 settlements in one millisecond")
        start, page = last, page + 1


def funding_history(start, end, client=None, symbols=None):
    """symbol -> table of every settlement in [start, end] (ms), for periods longer than a snapshot.
    A few `symbols` are asked for one by one, which takes fewer requests than all of them at once."""
    client, rows = client or Client(), []

    def save(_, path, **params):
        body = client.get(path, **params).content
        rows.extend(json.loads(body))
        return body

    for only in [{"symbol": s} for s in symbols] if symbols and len(symbols) <= 60 else [{}]:
        _funding(save, start, end, **only)
    return tables.api_funding(json.dumps(rows))


class Snapshot:
    """Tables from a saved snapshot."""

    def __init__(self, path):
        self.zip = zipfile.ZipFile(path)
        self.manifest = json.loads(self.zip.read("manifest.json"))
        self.symbols = self.manifest["symbols"]
        self.names = set(self.zip.namelist())

    def verify(self):
        """True if every response still has the hash it was saved with."""
        return all(hashlib.sha256(self.zip.read(m["name"])).hexdigest() == m["sha256"]
                   for m in self.manifest["responses"])

    def candles(self, dataset, symbol):
        name = f"{dataset}/{symbol}.json"
        columns = tables.KLINES if dataset == "klines" else tables.PREMIUM
        return tables.api_candles(self.zip.read(name), columns) if name in self.names else None

    def metrics(self, symbol):
        names = {e: f"metrics/{e}/{symbol}.json" for e in RATIOS}
        if not set(names.values()) <= self.names:
            return None
        return tables.api_metrics({e: self.zip.read(n) for e, n in names.items()})

    def funding(self):
        """symbol -> table. None if any page is missing, since a gap would look like "no settlement"."""
        if any(f["name"].startswith("funding/") for f in self.manifest["failed"]):
            return None
        rows = []
        for name in sorted(n for n in self.names if n.startswith("funding/")):
            rows += json.loads(self.zip.read(name))
        return tables.api_funding(json.dumps(rows))
