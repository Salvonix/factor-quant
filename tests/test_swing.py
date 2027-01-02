import numpy as np
import pandas as pd
import pytest
from intraday.backtest.costs import moomoo_basic, zero_cost

from factor import panel, setups, swing

DATES = pd.bdate_range("2020-01-01", periods=60)


def bars(close, open_=None, high=None, low=None):
    close = np.asarray(close, float)
    open_ = close if open_ is None else np.asarray(open_, float)
    high = np.maximum(open_, close) + 1 if high is None else np.asarray(high, float)
    low = np.minimum(open_, close) - 1 if low is None else np.asarray(low, float)
    return pd.DataFrame({"date": DATES[: len(close)], "open": open_, "high": high, "low": low, "close": close,
                         "adj_close": close, "volume": 1000, "dividends": 0.0, "splits": 0.0})


def flat(n=60, level=100.0):
    return np.full(n, level)


def signal_on(p, ticker, day, exit_day=None):
    entry = pd.DataFrame(False, p.dates, p.close.columns)
    entry.loc[DATES[day], ticker] = True
    ex = pd.DataFrame(False, p.dates, p.close.columns)
    if exit_day is not None:
        ex.loc[DATES[exit_day], ticker] = True
    score = pd.DataFrame(0.0, p.dates, p.close.columns)
    return swing.Setup("test", entry, score, ex)


def go(p, setup, exits=None, sizing=None, **kw):
    return swing.run(p, setup, costs=zero_cost(), exits=exits or swing.Exits(stop_atr=2, trail_atr=0),
                     sizing=sizing or swing.Sizing(risk=0.01, max_positions=10, max_weight=1.0), **kw)


def test_atr_and_rsi():
    p = panel.build({"SPY": bars(flat())})
    a = swing.atr(p)
    assert a["SPY"].iloc[:swing.ATR_DAYS - 1].isna().all()
    assert a["SPY"].iloc[-1] == pytest.approx(2.0)               # high - low = 2 every day
    up = pd.DataFrame({"X": np.arange(1.0, 20.0)})
    assert swing.rsi(up, 2)["X"].iloc[-1] == pytest.approx(100.0)
    down = pd.DataFrame({"X": np.arange(20.0, 1.0, -1)})
    assert swing.rsi(down, 2)["X"].iloc[-1] == pytest.approx(0.0)


def test_buys_at_next_open_sized_by_risk():
    open_ = flat().copy()
    open_[21] = 101.0                                             # the open after the signal
    p = panel.build({"SPY": bars(flat()), "A": bars(flat(), open_=open_, high=np.maximum(open_, 100) + 1,
                                                      low=np.minimum(open_, 100) - 1)})
    r = go(p, signal_on(p, "A", 20))
    buy = r.trades.iloc[0]
    assert buy["date"] == DATES[21] and buy["price"] == 101.0 and buy["reason"] == "entry"
    # 1% of 100,000 at risk over a stop 2 ATR (= 4) under the entry: 250 shares
    assert buy["qty"] == 250


def test_position_capped_by_max_weight():
    p = panel.build({"SPY": bars(flat()), "A": bars(flat())})
    r = go(p, signal_on(p, "A", 20), sizing=swing.Sizing(risk=0.01, max_positions=10, max_weight=0.2))
    assert r.trades.iloc[0]["qty"] == 200                         # 20% of 100,000 at 100


def test_stop_inside_the_day_fills_at_the_stop():
    low = flat() - 1
    low[30] = 90.0
    p = panel.build({"SPY": bars(flat()), "A": bars(flat(), low=low)})
    r = go(p, signal_on(p, "A", 20))
    t = r.round_trips.iloc[0]
    assert t["reason"] == "stop" and t["exit"] == pytest.approx(96.0)
    assert t["pnl"] == pytest.approx(-1000.0)                     # the 1% planned


def test_gap_under_the_stop_fills_at_the_open():
    o, c = flat().copy(), flat().copy()
    o[30:], c[30:] = 90.0, 90.0
    p = panel.build({"SPY": bars(flat()), "A": bars(c, open_=o)})
    t = go(p, signal_on(p, "A", 20)).round_trips.iloc[0]
    assert t["exit"] == pytest.approx(90.0) and t["exit_date"] == DATES[30]


def test_target_and_stop_in_one_day_counts_the_stop():
    high, low = flat() + 1, flat() - 1
    high[30], low[35], high[35] = 107.0, 90.0, 110.0
    p = panel.build({"SPY": bars(flat()), "A": bars(flat(), high=high, low=low)})
    t = go(p, signal_on(p, "A", 20), exits=swing.Exits(stop_atr=2, trail_atr=0, target_atr=3)).round_trips
    assert t.iloc[0]["reason"] == "target" and t.iloc[0]["exit"] == pytest.approx(106.0)
    p2 = panel.build({"SPY": bars(flat()), "A": bars(flat(), high=np.where(np.arange(60) == 30, 110, 101),
                                                       low=np.where(np.arange(60) == 30, 90, 99))})
    t2 = go(p2, signal_on(p2, "A", 20), exits=swing.Exits(stop_atr=2, trail_atr=0, target_atr=3)).round_trips
    assert t2.iloc[0]["reason"] == "stop"


def test_trailing_stop_rises_and_never_falls():
    c = np.r_[np.full(22, 100.0), np.linspace(100, 130, 15), np.full(23, 130.0)]
    c[45] = 118.0                                                 # a drop after the run-up
    p = panel.build({"SPY": bars(flat()), "A": bars(c)})
    t = go(p, signal_on(p, "A", 20), exits=swing.Exits(stop_atr=2, trail_atr=3)).round_trips.iloc[0]
    assert t["reason"] == "trailing" and t["exit_date"] == DATES[45]
    assert t["pnl"] > 0


def test_time_limit_and_signal_exit_sell_at_the_next_open():
    p = panel.build({"SPY": bars(flat()), "A": bars(flat())})
    t = go(p, signal_on(p, "A", 20), exits=swing.Exits(stop_atr=2, trail_atr=0, max_days=5)).round_trips.iloc[0]
    assert t["reason"] == "time" and t["entry_date"] == DATES[21] and t["exit_date"] == DATES[27]
    t = go(p, signal_on(p, "A", 20, exit_day=25)).round_trips.iloc[0]
    assert t["reason"] == "signal" and t["exit_date"] == DATES[26]


def test_slots_score_order_and_membership():
    frames = {"SPY": bars(flat())}
    for t in "ABCD":
        frames[t] = bars(flat())
    p = panel.build(frames)
    entry = pd.DataFrame(False, p.dates, p.close.columns)
    entry.loc[DATES[20], ["A", "B", "C", "D"]] = True
    score = pd.DataFrame({"SPY": 0.0, "A": 1.0, "B": 4.0, "C": 3.0, "D": 5.0}, index=p.dates)
    members = pd.DataFrame(True, p.dates, p.close.columns)
    members["D"] = False                                          # best score, but not a member
    r = go(p, swing.Setup("s", entry, score), sizing=swing.Sizing(risk=0.01, max_positions=2, max_weight=0.3),
           members=members)
    assert set(r.trades["ticker"]) == {"B", "C"}
    assert r.daily["positions"].max() == 2


def test_delisted_sold_at_last_close():
    c = flat().copy()
    c[40:] = np.nan
    c[39] = 110.0
    p = panel.build({"SPY": bars(flat()), "A": bars(c)})
    t = go(p, signal_on(p, "A", 20), exits=swing.Exits(stop_atr=2, trail_atr=0)).round_trips.iloc[0]
    assert t["reason"] == "delisted" and t["exit"] == pytest.approx(110.0)


def test_costs_come_out_of_the_pnl():
    p = panel.build({"SPY": bars(flat()), "A": bars(flat())})
    r = swing.run(p, signal_on(p, "A", 20, exit_day=30), costs=moomoo_basic(slippage_bps=5),
                  exits=swing.Exits(stop_atr=2, trail_atr=0), sizing=swing.Sizing(max_weight=1.0))
    t = r.round_trips.iloc[0]
    assert t["pnl"] < 0 and r.commission > 0
    assert r.daily["value"].iloc[-1] == pytest.approx(100_000 + t["pnl"])


def test_trade_stats():
    low = flat() - 1
    low[30] = 90.0
    p = panel.build({"SPY": bars(flat()), "A": bars(flat(), low=low)})
    s = swing.trade_stats(go(p, signal_on(p, "A", 20)))
    assert s["trades"] == 1 and s["win_rate"] == 0 and s["exit_stop"] == 1


def _rising_panel(n=400, seed=0):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2018-01-01", periods=n)
    frames = {}
    for t, drift in (("SPY", 0.0003), ("A", 0.001), ("B", -0.0005), ("C", 0.0004)):
        c = 100 * np.exp(np.cumsum(rng.normal(drift, 0.015, n)))
        frames[t] = pd.DataFrame({"date": dates, "open": c, "high": c * 1.01, "low": c * 0.99, "close": c,
                                  "adj_close": c, "volume": 1, "dividends": 0.0, "splits": 0.0})
    return panel.build(frames)


@pytest.mark.parametrize("name", list(setups.SETUPS))
def test_setups_use_only_the_past(name):
    p = _rising_panel()
    cut = p.dates[300]
    full = setups.make(name, p)
    early = setups.make(name, p.history(cut))
    for a, b in ((full.entry, early.entry), (full.exit, early.exit)):
        pd.testing.assert_frame_equal(a.loc[:cut], b.loc[:cut], check_dtype=False)
    r = swing.run(p, full, start=p.dates[260], costs=zero_cost())
    assert len(r.daily) == len(p.dates) - 260


def test_breakout_fires_on_a_new_high_above_the_trend():
    c = np.r_[np.linspace(50, 100, 250), np.full(10, 100.0), [105.0], np.full(9, 104.0)]
    dates = pd.bdate_range("2019-01-01", periods=len(c))
    f = pd.DataFrame({"date": dates, "open": c, "high": c, "low": c, "close": c, "adj_close": c, "volume": 1,
                      "dividends": 0.0, "splits": 0.0})
    p = panel.build({"SPY": f})
    e = setups.breakout(p).entry["SPY"]
    assert e.iloc[260] and not e.iloc[261:].any() and not e.iloc[250:260].any()
