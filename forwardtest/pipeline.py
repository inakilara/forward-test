"""Runs the steps in order. Each one reads only files left by the ones before, so it can be run alone or replaced.

    1 data        DATA_DIR/tables/...               prices, funding and whatever else the fund asks for
    2 fund        OUT/2_fund/compositions.parquet   what the fund wants to hold
    3 accounting  OUT/3_accounting/...              equity curve, and its profit by source and coin
    4 report      OUT/4_report/...                  tearsheets, plots and summary
"""
import argparse
import importlib
import sys
import tomllib
from pathlib import Path

import pandas as pd

from .fund import compositions

STEPS = ["data", "fund", "accounting", "report"]


def settings(path):
    """The settings file. Its folders are relative to it, and a fund module next to it can be imported."""
    path = Path(path).resolve()
    c = tomllib.loads(path.read_text())
    c["data"]["dir"] = path.parent / c["data"]["dir"]
    c["output"]["dir"] = path.parent / c["output"]["dir"]
    if str(path.parent) not in sys.path:
        sys.path.insert(0, str(path.parent))
    return c


def run(config, steps=STEPS):
    options = config["fund"]
    fund, store, out = importlib.import_module(options["module"]), config["data"]["dir"], config["output"]["dir"]
    file = out / "2_fund" / "compositions.parquet"
    if {"data", "fund"} & set(steps):
        needs = fund.needs(options)
        first, last = (needs.get(k) or pd.Timestamp(config["data"][k], tz="UTC") for k in ("first", "last"))
    if "data" in steps:
        from .data import step
        step.run(store, needs["symbols"], ["klines", "funding", *needs.get("datasets", [])],
                 first - pd.Timedelta(days=needs.get("history", 0)), last + pd.Timedelta("2h"))
    if "fund" in steps:
        c = fund.decide(store, first, last, options)
        digest = compositions.write(c, file)
        print(f"fund: {c['hour'].nunique()} decisions, {c['symbol'].nunique()} symbols, SHA-256 {digest}", flush=True)
    if "accounting" in steps:
        from .accounting import step
        step.run(file, store, out / "3_accounting", config["accounting"]["costs_bp"], config["accounting"]["equity"])
    if "report" in steps:
        from .report import step
        step.run(out / "3_accounting", file, out / "4_report", config["output"].get("title", "Fund"), config["output"].get("live_from"))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", default="config.toml", help="settings file")
    p.add_argument("--step", choices=STEPS, action="append", help="run only this step (can be repeated)")
    p.add_argument("--compositions", help="audit this file of compositions, or all the files of this folder, instead of running the fund step's own decisions")
    p.add_argument("--live-from", help="first day of the live record, for example 2027-02-01: the report separates it from the backtest")
    p.add_argument("--output", help="another output folder")
    a = p.parse_args(argv)
    c = settings(a.config)
    if a.compositions:
        c["fund"] = {"module": "forwardtest.fund.from_file", "file": Path(a.compositions).resolve()}
        c["output"]["title"] = f"Audit of {Path(a.compositions).name}"
    if a.live_from:
        c["output"]["live_from"] = a.live_from
    if a.output:
        c["output"]["dir"] = Path(a.output).resolve()
    run(c, [s for s in STEPS if not a.step or s in a.step])
