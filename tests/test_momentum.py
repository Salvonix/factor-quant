import numpy as np
import pandas as pd
import pytest
from intraday.backtest.costs import zero_cost

from factor import backtest, metrics, momentum, panel

DATES = pd.bdate_range("2019-01-01", "2021-12-31")
N = len(DATES)


def frame(closes):
    closes = np.asarray(closes, float)
    d = pd.DatetimeIndex(DATES[: len(closes)])
    return pd.DataFrame({"date": d, "open": closes, "high": closes, "low": closes, "close": closes,
                         "adj_close": closes, "volume": 1000, "dividends": 0.0, "splits": 0.0})


def growth(rate, n=N):
    return 100.0 * (1 + rate) ** np.arange(n)


@pytest.fixture
def p():
    late = np.full(N, 100.0)
    late[-15:] = np.linspace(100, 200, 15)                 # all its gain in the last three weeks
    return panel.build({
        "SPY": frame(growth(0.0003)),
        "FAST": frame(growth(0.002)),
        "MID": frame(growth(0.001)),
        "SLOW": frame(growth(-0.001)),
        "LATE": frame(late),
    })


def test_scores_rank_by_past_year_and_skip_the_last_month(p):
    s = momentum.scores(p, ["FAST", "MID", "SLOW", "LATE"])
    assert list(s.index) == ["FAST", "MID", "LATE", "SLOW"]      # LATE's jump falls in the skipped month
    assert s["LATE"] == pytest.approx(0.0)
    expected = 1.002 ** (momentum.LOOKBACK - momentum.SKIP) - 1
    assert s["FAST"] == pytest.approx(expected)


def test_no_score_without_a_full_year(p):
    young = p.history(DATES[200])                              # fewer than 252 days so far
    assert momentum.scores(young, ["FAST", "MID"]).empty


def test_a_stock_that_stopped_trading_gets_no_score():
    dead = growth(0.003)
    dead[-10:] = np.nan                                        # prices stop ten days ago
    q = panel.build({"SPY": frame(growth(0.0003)), "DEAD": frame(dead), "MID": frame(growth(0.001))})
    assert list(momentum.scores(q, ["DEAD", "MID"]).index) == ["MID"]


def test_only_members_are_scored(p):
    assert list(momentum.scores(p, ["MID", "SLOW"]).index) == ["MID", "SLOW"]


def test_strategy_picks_top_or_bottom_with_equal_weights(p):
    members = ["FAST", "MID", "SLOW", "LATE"]
    assert momentum.momentum(top=2)(DATES[-1], members, p) == {"FAST": 0.5, "MID": 0.5}
    assert momentum.momentum(top=2, side="bottom")(DATES[-1], members, p) == {"SLOW": 0.5, "LATE": 0.5}
    with pytest.raises(ValueError):
        momentum.momentum(side="middle")


def test_top_beats_bottom_in_a_backtest(p):
    common = dict(start="2020-01-01", costs=zero_cost(), fractional=True)
    top = backtest.run(p, momentum.momentum(top=1), name="top", **common)
    bottom = backtest.run(p, momentum.momentum(top=1, side="bottom"), name="bottom", **common)
    assert top.daily["value"].iloc[-1] > bottom.daily["value"].iloc[-1]
    held = {t for w in top.targets.values() for t in w}
    assert held == {"FAST"}


def test_name():
    assert momentum.name() == "momentum 12-1, top 50"
    assert momentum.name(25, 126, 21, "bottom") == "momentum 6-1, bottom 25"


def test_window_rebases_a_run(p):
    r = backtest.run(p, backtest.hold("SPY"), costs=zero_cost(), fractional=True, name="spy")
    w = metrics.window(r, "2021-01-01")
    assert w.daily.index[0] >= pd.Timestamp("2021-01-01")
    assert w.capital == pytest.approx(r.daily.loc[r.daily.index < "2021-01-01", "value"].iloc[-1])
    assert w.daily["value"].iloc[-1] / w.capital - 1 == pytest.approx(
        r.daily["value"].iloc[-1] / w.capital - 1)
    s = metrics.summary(w)
    assert s["cagr"] == pytest.approx(1.0003 ** 252 - 1, rel=0.05)
    with pytest.raises(ValueError):
        metrics.window(r, "2030-01-01")
