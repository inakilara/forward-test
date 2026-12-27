"""Step 4. From the accounting output to something to read.

    tearsheet.html           the fund: results, where they came from, exposure, coins
    quantstats_<period>.html the standard tearsheet of the quantstats package, from the daily returns
    summary.json             the same numbers, for other programs
    plots/                   every plot as PNG

There are two periods, `backtest` and `live`, and no number mixes them. Everything is backtest unless a first live day is given.
"""
import base64
import html
import io
import json
import logging
import warnings
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
import quantstats as qs

from ..fund.compositions import sha256
from . import plots

DAYS = 365  # crypto trades every day


def _stats(r):
    """Statistics of the quantstats package, on daily returns."""
    r = r.set_axis(pd.DatetimeIndex(r.index).tz_localize(None).as_unit("ns"))
    return {"days": len(r), "return": float((1 + r).prod() - 1), "return_a_year": float((1 + r).prod() ** (DAYS / len(r)) - 1),
            "sharpe": float(qs.stats.sharpe(r, periods=DAYS)), "sortino": float(qs.stats.sortino(r, periods=DAYS)),
            "volatility": float(qs.stats.volatility(r, periods=DAYS)), "drawdown": float(qs.stats.max_drawdown(r)),
            "best_day": float(r.max()), "worst_day": float(r.min()), "positive_days": float((r > 0).mean())}


def summary(hourly, daily, contribution):
    """The numbers of one period."""
    s = {"first_day": str(daily.index[0].date()), "last_day": str(daily.index[-1].date()), **_stats(daily["return"])}
    for c in [c for c in daily if c.startswith("return_")]:
        s[f"sharpe_{c[7:]}"] = _stats(daily[c])["sharpe"]
    s |= {"from_prices": float(daily["price"].sum()), "from_funding": float(daily["funding"].sum()), "from_costs": float(daily["cost"].sum()),
          "turnover_a_year": float(daily["turnover"].sum() * DAYS / len(daily)), "mean_gross": float(daily["gross"].mean()), "mean_net": float(daily["net"].mean()),
          "decisions": len(hourly), "missed_decisions": int(hourly["missed"].sum()), "hours_with_unpriced_coins": int((hourly["unpriced"] > 0).sum()),
          "symbols_traded": int((contribution != 0).sum())}
    return s


def _table(t):
    head = "".join(f"<th>{html.escape(str(c))}</th>" for c in t.columns)
    rows = "".join(f"<tr><th>{html.escape(str(i))}</th>" + "".join(f"<td>{html.escape(str(v))}</td>" for v in r) + "</tr>" for i, r in zip(t.index, t.to_numpy(), strict=True))
    return f'<div class="scroll"><table><thead><tr><th></th>{head}</tr></thead><tbody>{rows}</tbody></table></div>'


def _by_year(daily):
    rows = {}
    for y, d in daily.groupby(daily.index.year):
        s = _stats(d["return"])
        rows[y] = {"Days": len(d), "Return": f"{s['return']:.1%}", "Sharpe": f"{s['sharpe']:.2f}", "Volatility": f"{s['volatility']:.1%}", "Drawdown": f"{s['drawdown']:.1%}",
                   "Prices": f"{d['price'].sum():+.1%}", "Funding": f"{d['funding'].sum():+.1%}", "Costs": f"{d['cost'].sum():+.1%}"}
    return pd.DataFrame(rows).T


def _by_month(daily):
    r = daily["return"]
    m = (1 + r).groupby([r.index.year, r.index.month]).prod() - 1
    t = m.unstack().reindex(columns=range(1, 13)).map(lambda v: "" if pd.isna(v) else f"{v:.1%}")
    return t.set_axis("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), axis=1)


PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><style>
body{{font:15px/1.5 system-ui,sans-serif;color:#1f2328;background:#fff;max-width:920px;margin:32px auto;padding:0 16px}}h1{{font-size:24px;margin:0}}h2{{font-size:16px;margin:32px 0 4px}}
p{{color:#667078;margin:2px 0 10px}}img{{width:100%;height:auto}}.tiles{{display:grid;grid-template-columns:repeat(auto-fit,minmax(125px,1fr));gap:14px 20px;margin:22px 0}}
.tiles b{{display:block;font-size:21px;font-weight:600}}.tiles span{{color:#667078;font-size:13px}}.scroll{{overflow-x:auto}}table{{border-collapse:collapse;font-size:13px;width:100%;font-variant-numeric:tabular-nums}}
td,th{{padding:4px 8px;text-align:right;border-bottom:1px solid #e6e8ea;font-weight:400}}thead th{{color:#667078}}tbody th{{text-align:left}}code{{word-break:break-all;font-size:12px}}
</style></head><body><h1>{title}</h1><p>Paper fund: no real orders. Results after costs and funding.</p>{body}<h2>Input</h2><p>Compositions with SHA-256 <code>{compositions_sha256}</code>.</p></body></html>"""


def _periods(live_from, index):
    """name -> its days. A live day is a complete day from `live_from` on."""
    live = index >= live_from if live_from is not None else index != index
    return {k: v for k, v in {"live": live, "backtest": ~live}.items() if v.any()}


def _results(name, s):
    text = {"live": "Every decision was made at its hour, before its result was known.",
            "backtest": "Calculated afterwards, on past data. Not a record of decisions made at the time."}[name]
    head = f'<h2>{name.capitalize()}: {s["first_day"]} to {s["last_day"]}</h2><p>{text}'
    if s["days"] < 2:
        return head + " It has one day: the numbers start with the second.</p>"
    if s["days"] < 90:
        head += f" {s['days']} days are too few to judge the values per year."
    tiles = [("Return", f"{s['return']:.1%}"), ("Return a year", f"{s['return_a_year']:.1%}"), ("Sharpe", f"{s['sharpe']:.2f}"),
             *[(f"Sharpe at {k[7:-2]} bp", f"{v:.2f}") for k, v in s.items() if k.startswith("sharpe_")],
             ("Volatility", f"{s['volatility']:.1%}"), ("Worst drawdown", f"{s['drawdown']:.1%}"), ("Turnover a year", f"{s['turnover_a_year']:.0f}x"),
             ("Gross / net", f"{s['mean_gross']:.0%} / {s['mean_net']:+.0%}")]
    tiles = "".join(f"<div><b>{v}</b><span>{k}</span></div>" for k, v in tiles)
    return (f'{head}</p><div class="tiles">{tiles}</div><p>{s["decisions"]:,} hours, {s["missed_decisions"]} missed decisions, '
            f'{s["hours_with_unpriced_coins"]} hours with a coin without price.</p>')


def run(accounting, compositions, out, title, live_from=None):
    accounting, out = Path(accounting), Path(out)
    (out / "plots").mkdir(parents=True, exist_ok=True)
    for old in [*out.glob("*.html"), *(out / "plots").glob("*.png")]:
        old.unlink()  # a period that no longer exists must not leave its report behind
    hourly = pd.read_parquet(accounting / "hourly.parquet")
    coins = pd.read_parquet(accounting / "coins.parquet")
    daily = pd.read_csv(accounting / "daily.csv", index_col="day", parse_dates=True)
    if len(daily) < 2:
        raise SystemExit("report: at least two complete days are needed")
    live_from = pd.Timestamp(live_from, tz="UTC") if live_from else None
    before = (hourly["equity"] - hourly["price"] - hourly["funding"] + hourly["cost"]).reindex(coins["hour"]).to_numpy()
    coins = coins.assign(share=(coins["price"] + coins["funding"] - coins["cost"]) / before)

    periods, s = _periods(live_from, daily.index), {"compositions_sha256": sha256(compositions), "live_from": str(live_from.date()) if live_from is not None else None}
    contribution = {}
    for name in periods:  # the hour that ends at midnight belongs to the day before, as in the daily table
        inside = lambda t: (t > live_from) == (name == "live") if live_from is not None else t == t  # noqa: E731, B023
        contribution[name] = coins[inside(coins["hour"])].groupby("symbol")["share"].sum()
        s[name] = summary(hourly[inside(hourly.index)], daily[periods[name]], contribution[name])
    (out / "summary.json").write_text(json.dumps(s, indent=1))

    cut = live_from if len(periods) == 2 else None
    label = lambda name: f", {name}" if cut is not None else ""  # noqa: E731
    body = "".join(_results(name, s[name]) for name in periods)
    tables = "".join(f"<h2>By year{label(n)}</h2>" + _table(_by_year(daily[d])) + f"<h2>By month{label(n)}</h2>" + _table(_by_month(daily[d])) for n, d in periods.items())
    for name, head, text, figure in (
            ("growth", "Growth of 1", "", plots.growth(daily, cut)),
            ("drawdown", "Drawdown", "Distance from the highest point so far.", plots.drawdown(daily, cut)),
            ("sources", "Where the return came from", "Sum of the daily parts, without compounding.", plots.sources(daily, cut)),
            ("exposure", "Exposure", "Daily mean, as a share of equity. Net is longs minus shorts.", plots.exposure(daily, cut)),
            *((f"coins_{n}", f"Return by coin{label(n)}", "The coins that gave and took most, after costs and funding, without compounding.", plots.coins(c)) for n, c in contribution.items())):
        figure.savefig(out / "plots" / f"{name}.png", dpi=160)
        b = io.BytesIO()
        figure.savefig(b, format="svg", metadata={"Date": None})
        plt.close(figure)
        body += f'<h2>{head}</h2><p>{text}</p><img alt="{head}" src="data:image/svg+xml;base64,{base64.b64encode(b.getvalue()).decode()}">'
        if name == "sources":
            body += tables
    (out / "tearsheet.html").write_text(PAGE.format(title=html.escape(title), body=body, compositions_sha256=s["compositions_sha256"]))

    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
    for name, days in periods.items():
        if s[name]["days"] >= 30:  # it can't draw its plots with less
            r = daily.loc[days, "return"]
            r = r.set_axis(pd.DatetimeIndex(r.index).tz_localize(None).as_unit("ns"))
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                qs.reports.html(r, output=str(out / f"quantstats_{name}.html"), title=f"{title}, {name}", periods_per_year=DAYS)
            plt.close("all")
        print(f"report: {name}, {s[name]['days']} days, Sharpe {s[name]['sharpe']:.2f}, {s[name]['return']:.1%}, drawdown {s[name]['drawdown']:.1%}", flush=True)
    print(f"report: {out / 'tearsheet.html'}", flush=True)
    return s
