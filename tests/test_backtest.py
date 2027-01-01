import math

import numpy as np
import pandas as pd
import pytest
from intraday.backtest.costs import moomoo_basic, zero_cost

from factor import backtest, metrics, panel

DATES = pd.bdate_range("2020-01-01", "2021-12-31")


def frame(closes, dividends=None, dates=DATES):
    closes = np.asarray(closes, float)
    d = pd.DatetimeIndex(dates[: len(closes)])
    f = pd.DataFrame({"date": d, "open": closes, "high": closes, "low": closes, "close": closes,
                      "adj_close": closes, "volume": 1000, "dividends": 0.0, "splits": 0.0})
    for day, amount in (dividends or {}).items():
        f.loc[f["date"] == pd.Timestamp(day), "dividends"] = amount
    return f


N = len(DATES)


def growth(rate_per_day, n=N, start=100.0):
    return start * (1 + rate_per_day) ** np.arange(n)


def make(frames):
    return panel.build(frames)


def test_total_return_index_reinvests_dividends():
    close = pd.DataFrame({"A": [100.0, 100.0, 100.0]})
    div = pd.DataFrame({"A": [0.0, 2.0, 0.0]})
    tri = panel.total_return_index(close, div)
    assert list(tri["A"].round(6)) == [1.0, 1.02, 1.02]


def test_rebalance_dates():
    m = backtest.rebalance_dates(DATES, "M")
    assert len(m) == 24 and m[0] == pd.Timestamp("2020-01-31") and m[-1] == pd.Timestamp("2021-12-31")
    assert len(backtest.rebalance_dates(DATES, "Q")) == 8 and len(backtest.rebalance_dates(DATES, "Y")) == 2


def test_holding_spy_without_costs_tracks_its_price():
    p = make({"SPY": frame(growth(0.0004))})
    r = backtest.run(p, backtest.hold("SPY"), capital=100_000, costs=zero_cost(), fractional=True)
    # bought at the second day's open (the first signal is the first day's close), then just held
    expected = 100_000 * p.close["SPY"].iloc[-1] / p.open["SPY"].iloc[1]
    assert r.daily["value"].iloc[-1] == pytest.approx(expected, rel=1e-9)
    assert (r.trades["reason"] == "rebalance").sum() == 1                 # no churn afterwards


def test_signals_trade_at_the_next_open_not_on_their_own_prices():
    # A jumps 10% on the last day of January, the day the strategy decides to buy it
    closes = np.full(len(DATES), 100.0)
    jump = DATES.get_loc(pd.Timestamp("2020-01-31"))
    closes[jump:] = 110.0
    p = make({"SPY": frame(np.full(len(DATES), 100.0)), "A": frame(closes)})

    def buy_a_in_february(d, members, history):
        return {"A": 1.0} if d >= pd.Timestamp("2020-01-31") else {}
    r = backtest.run(p, buy_a_in_february, costs=zero_cost(), fractional=True)
    first = r.trades.iloc[0]
    assert first["date"] == pd.Timestamp("2020-02-03") and first["price"] == 110.0   # after the jump
    assert r.daily["value"].iloc[-1] == pytest.approx(100_000)                        # no gain from it


def test_dividends_are_paid_after_the_us_tax():
    div_day = "2020-06-15"
    p = make({"SPY": frame(np.full(len(DATES), 100.0), dividends={div_day: 2.0})})
    r = backtest.run(p, backtest.hold("SPY"), capital=10_000, costs=zero_cost(), fractional=True)
    assert r.dividends == pytest.approx(100 * 2.0 * 0.9) and r.dividend_tax == pytest.approx(100 * 2.0 * 0.1)
    japan = backtest.run(p, backtest.hold("SPY"), capital=10_000, costs=zero_cost(), fractional=True,
                         dividend_tax=backtest.TAX_JAPAN_TAXABLE)
    assert japan.dividends == pytest.approx(200 * (1 - 0.282835))


def test_a_stock_that_stops_trading_is_sold_at_its_last_close():
    gone = frame(np.full(120, 50.0))                                    # stops after 120 days
    p = make({"SPY": frame(np.full(len(DATES), 100.0)), "GONE": gone})
    r = backtest.run(p, lambda d, m, h: {"GONE": 1.0}, capital=10_000, costs=zero_cost(), fractional=True)
    sold = r.trades[r.trades["reason"] == "delisted"]
    assert len(sold) == 1 and sold.iloc[0]["price"] == 50.0
    assert r.daily["value"].iloc[-1] == pytest.approx(10_000)
    assert (r.trades["ticker"] == "GONE").sum() == 2          # not bought again: no price, not tradable


def test_only_index_members_of_the_day_are_offered(sample):
    t = sample
    dates = pd.bdate_range("2015-01-01", "2016-12-31")
    frames = {s: frame(np.full(len(dates), 100.0), dates=dates) for s in ["SPY", "AAPL", "AAL", "TWTR", "MSFT"]}
    p = make(frames)
    seen = {}

    def spy_only(d, members, history):
        seen[d] = members
        return {}
    backtest.run(p, spy_only, intervals=t)
    first = min(seen)
    assert "AAL" not in seen[first] and "AAL" in seen[pd.Timestamp("2015-03-31")]      # joined 2015-03-23
    assert "TWTR" not in seen[pd.Timestamp("2016-11-30")]              # joined in 2018
    assert "SPY" not in seen[pd.Timestamp("2016-11-30")]               # not an index member


def test_equal_weight_with_costs_and_whole_shares():
    frames = {"SPY": frame(growth(0.0003)), "A": frame(growth(0.0006)), "B": frame(growth(0.0)),
              "C": frame(growth(-0.0002, start=900.0))}
    p = make(frames)
    free = backtest.run(p, backtest.equal_weight(), intervals=None, costs=zero_cost(), fractional=True)
    paid = backtest.run(p, backtest.equal_weight(), intervals=None, costs=moomoo_basic(), fractional=False)
    assert paid.daily["value"].iloc[-1] < free.daily["value"].iloc[-1]
    assert paid.commission > 0 and (paid.trades["qty"] % 1 == 0).all()
    assert paid.daily["cash"].min() >= -1e-6                            # never borrows


def test_metrics_against_the_benchmark():
    frames = {"SPY": frame(growth(0.0004)), "A": frame(growth(0.0008))}
    p = make(frames)
    bench = backtest.run(p, backtest.hold("SPY"), costs=zero_cost(), fractional=True, name="SPY")
    a = backtest.run(p, backtest.hold("A"), costs=zero_cost(), fractional=True, name="A")
    s = metrics.summary(a, bench)
    assert s["excess_cagr"] > 0 and s["max_drawdown"] == 0 and s["years"] == pytest.approx(2.0, abs=0.01)
    assert math.isclose(metrics.summary(bench, bench)["excess_cagr"], 0, abs_tol=1e-12)
    t = metrics.table([a], bench)
    assert list(t.index) == ["SPY", "A"]
    y = metrics.yearly_returns(bench, a)
    assert list(y.index) == [2020, 2021] and (y["A"] > y["SPY"]).all()
