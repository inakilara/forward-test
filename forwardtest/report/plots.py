"""Plots of the tearsheet. Each function draws one figure from the accounting tables."""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.dates import date2num  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

TEAL, PLUM, OCHRE = "#00917c", "#8a2f7d", "#b8860b"
INK, MUTED, GRID = "#1f2328", "#667078", "#e6e8ea"
# Some symbols have Chinese characters: the first of these fonts that is installed draws them
CHINESE = [f for f in ("Arial Unicode MS", "Noto Sans CJK SC", "Noto Sans CJK JP", "Microsoft YaHei", "WenQuanYi Zen Hei") if f in font_manager.get_font_names()][:1]
plt.rcParams.update({"font.family": ["sans-serif", *CHINESE], "font.size": 9, "text.color": INK, "axes.edgecolor": GRID, "axes.labelcolor": MUTED,
                     "xtick.color": MUTED, "ytick.color": MUTED, "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
                     "axes.grid": True, "axes.grid.axis": "y", "grid.color": GRID, "axes.axisbelow": True, "ytick.left": False,
                     "legend.frameon": False, "svg.hashsalt": "forwardtest"})
PERCENT = FuncFormatter(lambda v, _: f"{100 * v:g}%")


def _axes(height=2.6):
    return plt.subplots(figsize=(9, height), layout="constrained")


def _cut(ax, live_from, names=True):
    """A line where the live record starts, with the backtest shaded. The names go above the plot, unless a legend is there."""
    if live_from is None:
        return
    left, right, live_from = *ax.get_xlim(), date2num(live_from)
    ax.axvspan(left, live_from, color=MUTED, alpha=.08, lw=0)
    ax.axvline(live_from, color=INK, lw=1, ls=(0, (3, 2)))
    ax.set_xlim(left, right)
    for text, side, x in (("Backtest", "right", -5), ("Live", "left", 5)) if names else ():
        ax.annotate(text, (live_from, 1), (x, 3), xycoords=("data", "axes fraction"), textcoords="offset points", ha=side, va="bottom", color=MUTED, fontsize=8)


def _lines(series, height=2.6, live_from=None):
    """`series`: name -> (values, colour). Names go at the end of the lines when they don't collide, and always in the legend."""
    f, ax = _axes(height)
    for name, (y, colour) in series.items():
        ax.plot(y.index, y, color=colour, lw=1.8, label=name)
    ax.axhline(0, color=MUTED, lw=.7)
    ax.yaxis.set_major_formatter(PERCENT)
    ax.margins(x=0.01)
    ax.legend(ncols=len(series), loc="lower left", bbox_to_anchor=(0, 1), handlelength=1.2)
    _cut(ax, live_from, names=False)
    return f


def growth(daily, live_from=None):
    f, ax = _axes(3)
    e = (1 + daily["return"]).cumprod()
    ax.plot(e.index, e, color=TEAL, lw=1.8)
    ax.annotate(f"{e.iloc[-1]:.2f}", (e.index[-1], e.iloc[-1]), (5, 0), textcoords="offset points", va="center")
    ax.axhline(1, color=MUTED, lw=.7)
    ax.margins(x=0.01)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))
    _cut(ax, live_from)
    return f


def drawdown(daily, live_from=None):
    f, ax = _axes(1.9)
    e = (1 + daily["return"]).cumprod()
    d = e / e.cummax().clip(lower=1) - 1
    ax.fill_between(d.index, d, 0, color=PLUM, alpha=.25, lw=0)
    ax.plot(d.index, d, color=PLUM, lw=1)
    ax.yaxis.set_major_formatter(PERCENT)
    ax.margins(x=0.01)
    _cut(ax, live_from)
    return f


def sources(daily, live_from=None):
    return _lines({"Prices": (daily["price"].cumsum(), TEAL), "Funding": (daily["funding"].cumsum(), PLUM), "Costs": (daily["cost"].cumsum(), OCHRE)}, live_from=live_from)


def exposure(daily, live_from=None):
    return _lines({"Gross": (daily["gross"], TEAL), "Net": (daily["net"], PLUM)}, 2.2, live_from)


def coins(contribution, n=10):
    """The coins that gave and took most."""
    c = contribution.sort_values()
    c = c if len(c) <= 2 * n else c.iloc[[*range(n), *range(len(c) - n, len(c))]]
    f, ax = _axes(.6 + .2 * len(c))
    ax.barh(c.index, c, color=[TEAL if v > 0 else PLUM for v in c], height=.7)
    ax.axvline(0, color=MUTED, lw=.7)
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", visible=True)
    ax.xaxis.set_major_formatter(PERCENT)
    for i, v in enumerate(c):
        ax.annotate(f"{v:+.1%}", (v, i), (4 if v > 0 else -4, 0), textcoords="offset points", va="center", ha="left" if v > 0 else "right", fontsize=8)
    ax.margins(x=.12, y=.02)
    return f
