# forwardtest

Paper record of a fund of strategies on crypto perpetual futures, and the code to check it. No real orders and no exchange keys.

**Status:** the pipeline works. The live record hasn't started.

## The pipeline

Each step has its folder and reads only the files left by the steps before it, so any of them can be run alone or replaced.

| Step | Folder | Reads | Produces |
|---|---|---|---|
| 1 data | `forwardtest/data` | Binance's public archive and API | one table per coin of prices, funding and whatever else the fund needs |
| 2 fund | `forwardtest/fund` | those tables | `compositions.parquet`: what the fund wants to hold at each hour |
| 3 accounting | `forwardtest/accounting` | compositions, prices and funding | equity curve, and the profit from prices, funding and costs, by hour and coin |
| 4 report | `forwardtest/report` | the accounting | tearsheets, plots and a summary |

```bash
pip install -e .        # Python 3.12 or later
python run.py           # all the steps, with the example fund of config.toml
```

The results are in `output/`: start with `output/4_report/tearsheet.html`. To run one step: `python run.py --step report`.

## What is public and what isn't

Everything except how our fund decides. We run this same code, with another module in the place of step 2. What the fund is based on, in general terms, is in [docs/FUND.md](docs/FUND.md).

`forwardtest/fund/example.py` is a simple fund that shows how the pipeline works. It isn't ours, and it isn't meant to make money. To try your own, write a module with the two functions described in `forwardtest/fund/__init__.py` and name it in `config.toml`.

## Auditing our fund

The net composition of the fund at each hour is published: the backtest in one file, and the live record in weekly files, one week later. To check our results, give the folder of the record's repo to the pipeline. It downloads the prices and funding from Binance and does the accounting again. For the whole period, backtest included, that takes about 2 hours and 1.3 GB.

```bash
python run.py --compositions ../record/compositions --live-from 2027-01-04 --output audit
```

| Column | Content |
|---|---|
| `hour` | when it was decided, UTC |
| `symbol` | for example BTCUSDT |
| `weight` | signed share of the fund's equity: -0.05 is a 5% short |

An hour without rows is a missed decision, and the positions are kept. An hour with nothing to hold has the single row `CASH`, 0.

**Was it really decided then?** A fingerprint of every decision is public from the hour it is made, and each one includes the one before. When the composition comes out, this checks that it is the same one, and that no hour was changed, removed or added:

```bash
python scripts/verify.py ../record
```

What is hashed, and what this proves and doesn't: [docs/FINGERPRINTS.md](docs/FINGERPRINTS.md).

## Backtest and live

The reports separate the two, and no number mixes them. The live record starts on a fixed day, when the rules are final. Everything before that day is a backtest: the same rules calculated afterwards, on data that was also used to design them. Expect the live results to be worse.

## Accounting rules

| Item | Rule |
|---|---|
| Fill | one hour after the decision, at the price of that hour |
| Position | every coin is brought to its target every hour, as a share of the equity at that time |
| Funding | charged at each settlement, on what was held into it |
| Costs | 4 bp of the traded amount. The result with 8 bp is reported too |
| Losses | charged in full, with no liquidation shortcut |
| Delisted coin | closed at its last price after 6 hours without one |

## Other files

| Path | Content |
|---|---|
| `docs/binance_endpoints.md` | limits of each endpoint, and whether the live data equals the archive |
| `scripts/` | check the live record, save a live snapshot, and compare live data with the archive |
| `tests/` | hand-made examples with exact results: `pip install pytest && pytest` |

The statistics come from [a fork of quantstats](https://github.com/inakilara/quantstats/tree/fixes-365) that counts 365 days a year and corrects several calculations.
