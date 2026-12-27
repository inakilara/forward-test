"""Binance's public archive (data.binance.vision). Files are kept exactly as downloaded, after their checksum passes."""
import hashlib
import os
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import requests

from . import tables

FILES = "https://data.binance.vision/"
LISTING = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
ROOT = "data/futures/um"
FOLDER = {"klines": "klines/{s}/1h/{s}-1h-", "premium": "premiumIndexKlines/{s}/1h/{s}-1h-",
          "funding": "fundingRate/{s}/{s}-fundingRate-", "metrics": "metrics/{s}/{s}-metrics-"}
PERIODS = {"klines": ("monthly", "daily"), "premium": ("monthly", "daily"), "funding": ("monthly",),
           "metrics": ("daily",)}
NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"


class ChecksumError(Exception):
    pass


def _get(session, url, params=None, tries=5):
    """GET that tries again after a timeout, a broken connection, or a server error."""
    for attempt in range(tries):
        try:
            r = session.get(url, params=params, timeout=30)
            if r.status_code < 500 and r.status_code != 429:
                return r
            r.raise_for_status()
        except requests.RequestException:
            if attempt == tries - 1:
                raise
        time.sleep(2 ** attempt)


def key(dataset, symbol, period):
    """`period` is "2026-11" for a monthly file or "2026-11-30" for a daily one."""
    span = {7: "monthly", 10: "daily"}[len(period)]
    if span not in PERIODS[dataset]:
        raise ValueError(f"the archive has no {span} {dataset} files")
    return f"{ROOT}/{span}/{FOLDER[dataset].format(s=symbol)}{period}.zip"


def fetch(k, store, session=requests):
    """Bytes of an archive file, from `store` if already there. None if the archive doesn't have it."""
    path = Path(store) / k
    if path.exists():
        return path.read_bytes()
    r = _get(session, FILES + k)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    c = _get(session, FILES + k + ".CHECKSUM")
    c.raise_for_status()
    if hashlib.sha256(r.content).hexdigest() != c.text.split()[0]:
        raise ChecksumError(k)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.write_bytes(r.content)
    part.replace(path)
    return r.content


def load(dataset, symbol, period, store, session=requests):
    body = fetch(key(dataset, symbol, period), store, session)
    if body is None:
        return None
    if dataset == "klines":
        return tables.archive_candles(body, tables.KLINES)
    if dataset == "premium":
        return tables.archive_candles(body, tables.PREMIUM)
    return tables.archive_funding(body) if dataset == "funding" else tables.archive_metrics(body)


def _pages(prefix, delimiter, session):
    marker = ""
    while True:
        r = _get(session, LISTING, {"prefix": prefix, "delimiter": delimiter, "marker": marker})
        r.raise_for_status()
        page = ET.fromstring(r.content)
        yield page
        if page.findtext(NS + "IsTruncated") != "true":
            return
        keys = [e.text for e in page.iter(NS + "Key")]
        marker = page.findtext(NS + "NextMarker") or keys[-1]


def symbols(dataset="klines", session=requests):
    """Every symbol the archive has ever had, delisted ones included."""
    prefix = f"{ROOT}/{PERIODS[dataset][0]}/{FOLDER[dataset].split('/')[0]}/"
    found = [e.text for page in _pages(prefix, "/", session)
             for e in page.iterfind(f"{NS}CommonPrefixes/{NS}Prefix")]
    return sorted(p[len(prefix):].strip("/") for p in found)


def periods(dataset, symbol, span, session=requests):
    """Months or days for which the archive has a file."""
    prefix = f"{ROOT}/{span}/{FOLDER[dataset].format(s=symbol)}"
    found = [e.text for page in _pages(prefix, "", session) for e in page.iter(NS + "Key")]
    return sorted(m[1] for k in found if (m := re.fullmatch(re.escape(prefix) + r"([\d-]+)\.zip", k)))
