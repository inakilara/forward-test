"""Hand-made examples: the expected numbers are worked out in the comments."""
import json

import numpy as np
import pandas as pd
import pytest

from forwardtest.accounting.book import Book, daily_returns, replay

exact = lambda x: pytest.approx(x, rel=1e-12, abs=1e-12)  # noqa: E731
T0 = pd.Timestamp("2026-01-01", tz="UTC")
hours = lambda n: pd.date_range(T0, periods=n, freq="h")  # noqa: E731


def test_long_that_rises():
    b = Book(1000.0)
    h = b.step({"A": 100}, targets={"A": 0.5})  # buys 500 = 5 units, cost 500 x 0.0004 = 0.20
    assert (h.traded, h.cost, h.equity) == (exact(500), exact(0.20), exact(999.80))
    h = b.step({"A": 110})  # 5 x 10 = +50
    assert (h.price, h.traded, h.equity) == (exact(50), 0, exact(1049.80))


def test_short_that_triples_is_cut_back_and_not_topped_up():
    b = Book(1000.0)
    b.step({"A": 10}, targets={"A": -0.1}, cost=0)  # sells 100 = 10 units
    h = b.step({"A": 30}, targets={"A": -0.1}, cost=0)
    # loses 10 x 20 = 200, equity 800. The short is now 300, or 37.5% of equity. Target 80: buys back 220.
    assert (h.price, h.equity, h.traded, h.gross) == (exact(-200), exact(800), exact(220), exact(0.1))
    assert b.units["A"] == exact(-80 / 30)
    h = b.step({"A": 10}, cost=0)  # back to 10: the 2.667 units left win 20 each = 53.33, not the 200 that were lost
    assert h.equity == exact(800 + 160 / 3)


def test_short_that_triples_and_is_not_touched():
    b = Book(1000.0)
    b.step({"A": 10}, targets={"A": -0.1})  # cost 100 x 0.0004 = 0.04
    b.step({"A": 30})
    assert b.equity == exact(799.96) and b.weights()["A"] == exact(-300 / 799.96)


def test_loss_larger_than_the_equity_is_charged_in_full():
    b = Book(1000.0)
    b.step({"A": 10}, targets={"A": -1.0}, cost=0)  # sells 100 units
    h = b.step({"A": 30}, targets={"A": -1.0}, cost=0)  # loses 2000: equity -1000, closed, and nothing opens again
    assert h.equity == exact(-1000) and b.units == {}
    assert b.step({"A": 10}, targets={"A": -1.0}, cost=0).equity == exact(-1000) and b.units == {}


def test_funding():
    b = Book(1000.0)
    b.step({"A": 100, "B": 10}, targets={"A": 0.5, "B": -0.3}, cost=0)  # 5 units of A, -30 units of B
    # A goes to 120: +100, then pays 600 x 0.001 = 0.60. B stays: receives 300 x 0.002 = 0.60. C isn't held.
    h = b.step({"A": 120, "B": 10}, {"A": 0.001, "B": 0.002, "C": 0.5}, cost=0)
    assert (h.price, h.funding, h.equity) == (exact(100), exact(0), exact(1100))
    h = b.step({"A": 120, "B": 10}, {"A": -0.001}, cost=0)  # negative rate: the long receives 0.60
    assert h.funding == exact(0.6)


def test_funding_is_for_what_was_held_into_the_settlement():
    b = Book(1000.0)
    assert b.step({"A": 100}, {"A": 0.01}, {"A": 0.5}, cost=0).funding == 0  # opened at the settlement: doesn't pay
    assert b.step({"A": 100}, {"A": 0.01}, {}, cost=0).funding == exact(-5)  # closed at the settlement: pays 500 x 0.01


def test_flip_and_close_pay_for_all_that_is_traded():
    b = Book(1000.0)
    b.step({"A": 100}, targets={"A": 0.5}, cost=0)
    h = b.step({"A": 100}, targets={"A": -0.2}, cost=0.001)  # sells 500 and 200 more: cost 0.70
    assert (h.traded, h.equity) == (exact(700), exact(999.30))
    h = b.step({"A": 100}, targets={}, cost=0.001)  # buys back 200: 0.20
    assert (h.traded, h.equity, b.units) == (exact(200), exact(999.10), {})


def test_missed_decision_keeps_the_units():
    b = Book(1000.0)
    b.step({"A": 100}, targets={"A": 0.5}, cost=0)
    h = b.step({"A": 200}, targets=None)
    assert h.traded == 0 and b.units == {"A": 5.0} and h.gross == exact(1000 / 1500)


def test_coin_without_a_price_is_kept_and_reported():
    b = Book(1000.0)
    b.step({"A": 100, "B": 100}, targets={"A": 0.5}, cost=0)
    h = b.step({"A": float("nan"), "B": 100}, targets={"B": 0.1, "C": 0.1}, cost=0)
    assert h.unpriced == ["A", "C"] and b.units == {"A": 5.0, "B": 1.0} and h.equity == exact(1000)
    assert b.step({"A": 90, "B": 100}, targets={}, cost=0).equity == exact(950)  # the loss arrives with the next price


def test_wrong_input_is_refused():
    with pytest.raises(ValueError):
        Book().step({"A": 0}, targets={"A": 0.1})
    with pytest.raises(ValueError):
        Book().step({"A": 1}, targets={"A": float("nan")})


def test_state_goes_through_json():
    a = Book(1000.0)
    a.step({"A": 100, "B": 7}, targets={"A": 0.31, "B": -0.27})
    b = Book(**json.loads(json.dumps(a.state())))
    assert a.step({"A": 93, "B": 8}, {"A": 1e-4}, {"A": 0.1}) == b.step({"A": 93, "B": 8}, {"A": 1e-4}, {"A": 0.1})


def test_replay_fills_one_hour_after_the_decision():
    t = hours(4)
    prices = pd.DataFrame({"A": [100.0, 200.0, 220.0, 220.0]}, t)
    targets = pd.DataFrame({"A": [1.0, 1.0, 0.0]}, t[:3])
    r, _ = replay(prices, targets, cost=0)
    # decided at 00:00 and filled at 01:00: misses the double, gets the +10%; closed at 03:00
    assert r["equity"].tolist() == [1.0, 1.0, exact(1.1), exact(1.1)] and r["gross"].iloc[-1] == 0


def test_replay_keeps_the_units_when_a_decision_is_missing():
    t = hours(5)
    prices = pd.DataFrame({"A": [100.0, 100.0, 200.0, 200.0, 200.0]}, t)
    targets = pd.DataFrame({"A": [0.5, np.nan, 0.5]}, t[:3])
    r, _ = replay(prices, targets, cost=0)
    assert r["gross"].tolist() == [0, exact(0.5), exact(2 / 3), exact(0.5), exact(0.5)]  # at 02:00 the 0.5 became 1.0, equity 1.5
    assert r["traded"].tolist()[2] == 0


def test_replay_refuses_a_coin_that_appears_twice():
    p = pd.DataFrame([[1.0, 2.0], [1.0, 2.0]], hours(2), ["A", "A"])
    with pytest.raises(ValueError):
        replay(p, p[[]])


def test_profit_adds_up_and_matches_a_separate_calculation():
    rng, n, k = np.random.default_rng(0), 500, 8
    t, c = hours(n), list("ABCDEFGH")
    p = 50 * np.exp(rng.normal(0, 0.02, (n, k)).cumsum(0))
    w = rng.normal(0, 0.1, (n, k))
    f = np.where(np.arange(n)[:, None] % 8 == 0, rng.normal(0, 1e-3, (n, k)), 0)
    r, coins = replay(pd.DataFrame(p, t, c), pd.DataFrame(w, t, c), pd.DataFrame(f, t, c))
    parts = coins.groupby("hour")[["price", "funding", "cost", "traded"]].sum()
    pd.testing.assert_frame_equal(parts, r.loc[parts.index, list(parts)], check_names=False, check_freq=False)
    assert r["equity"].iloc[-1] == exact(1 + r["price"].sum() + r["funding"].sum() - r["cost"].sum())
    e, u = 1.0, np.zeros(k)  # the same rules, written again with arrays
    for i in range(1, n):
        e += u @ (p[i] - p[i - 1]) - (u * p[i]) @ f[i]
        new = w[i - 1] * e / p[i]
        e, u = e - 4e-4 * np.abs(new - u) @ p[i], new
    assert r["equity"].iloc[-1] == pytest.approx(e, rel=1e-10)


def test_daily_returns_are_complete_utc_days():
    e = pd.Series(np.arange(100, 160, dtype=float), pd.date_range("2025-12-31 20:00", periods=60, freq="h", tz="UTC"))
    r = daily_returns(e)  # midnights at 104, 128 and 152
    assert r.tolist() == [exact(128 / 104 - 1), exact(152 / 128 - 1)] and str(r.index[0].date()) == "2026-01-01"


def test_a_delisted_coin_is_closed_at_its_last_price():
    t = hours(12)
    prices = pd.DataFrame({"A": [100.0, 100.0, 90.0] + [np.nan] * 9}, t)
    targets = pd.DataFrame({"A": [0.5] * 12}, t)
    r, coins = replay(prices, targets, cost=0.001, gone=6)
    assert (r["gross"].iloc[2:8] > 0).all() and (r["gross"].iloc[8:] == 0).all()  # 6 hours without a price: 03:00 to 08:00
    assert coins["hour"].max() == t[8] and r["equity"].iloc[-1] == r["equity"].iloc[8]
