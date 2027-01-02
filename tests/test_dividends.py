import numpy as np
import pandas as pd
import pytest
from intraday.backtest.costs import zero_cost

from factor import backtest, dividends, panel

DATES = pd.bdate_range("2008-01-01", "2021-06-30")
N = len(DATES)


def frame(closes, divs=None, dates=DATES):
    closes = np.asarray(closes, float)
    d = pd.DatetimeIndex(dates[: len(closes)])
    f = pd.DataFrame({"date": d, "open": closes, "high": closes, "low": closes, "close": closes,
                      "adj_close": closes, "volume": 1000, "dividends": 0.0, "splits": 0.0})
    for day, amount in (divs or {}).items():
        f.loc[f["date"] == pd.Timestamp(day), "dividends"] = amount
    return f


def quarterly(first_year, last_year, per_year, day="15"):
    """Four payments a year, the yearly total from ``per_year(year)``."""
    out = {}
    for y in range(first_year, last_year + 1):
        for m in ("02", "05", "08", "11"):
            out[pd.bdate_range(f"{y}-{m}-{day}", periods=1)[0]] = per_year(y) / 4
    return out


@pytest.fixture
def p():
    flat = np.full(N, 100.0)
    cut = quarterly(2008, 2021, lambda y: 2.0 + 0.1 * (y - 2008) - (1.0 if y == 2015 else 0))
    slip = quarterly(2008, 2021, lambda y: 1.0 + 0.1 * (y - 2008))
    # one November payment slides to January: 2013 looks short, 2014 long
    nov13 = pd.bdate_range("2013-11-15", periods=1)[0]
    slip[pd.bdate_range("2014-01-15", periods=1)[0]] = slip.pop(nov13)
    young = np.full(N, np.nan)
    young[DATES >= "2012-01-01"] = 50.0
    return panel.build({
        "SPY": frame(flat),
        "GROW": frame(flat, quarterly(2008, 2021, lambda y: 1.0 + 0.1 * (y - 2008))),
        "HIGH": frame(flat, quarterly(2008, 2021, lambda y: 8.0 + 0.1 * (y - 2008))),   # 8%+ yield
        "CUT": frame(flat, cut),
        "FLAT": frame(flat, quarterly(2008, 2021, lambda y: 1.0)),
        "SLIP": frame(flat, slip),
        "YOUNG": frame(young, quarterly(2012, 2021, lambda y: 1.0 + 0.1 * (y - 2012))),
        "NONE": frame(flat),
    })


ALL = ["GROW", "HIGH", "CUT", "FLAT", "SLIP", "YOUNG", "NONE"]


def test_yearly_counts_only_complete_years(p):
    h = p.history("2019-06-28")
    totals = dividends.yearly(h, ["GROW"])
    assert int(totals.index[-1]) == 2018
    assert totals.loc[2018, "GROW"] == pytest.approx(2.0)


def test_ten_years_of_increases(p):
    h = p.history("2019-06-28")                       # complete years 2008..2018: 10 increases
    assert dividends.growers(h, ALL) == ["GROW", "HIGH"]


def test_cut_and_slipped_payment_exclude_for_a_while(p):
    late = p.history("2021-06-30")                    # complete years up to 2020
    six = dividends.growers(late, ALL, years=6)       # 2014..2020
    assert "CUT" not in six                           # 2015 fell below 2014
    assert "SLIP" not in six                          # 2014 got five payments, so 2015 looks lower
    five = dividends.growers(late, ALL, years=5)      # 2015..2020: both rose every year since
    assert {"CUT", "SLIP"} <= set(five)
    assert "FLAT" not in five and "NONE" not in five


def test_no_history_before_listing_is_not_a_record(p):
    h = p.history("2021-06-30")                       # YOUNG listed 2012; 2012..2020 is only 9 years
    assert "YOUNG" not in dividends.growers(h, ALL, years=10)
    assert "YOUNG" in dividends.growers(h, ALL, years=8)


def test_too_little_history_gives_nothing(p):
    assert dividends.growers(p.history("2012-06-29"), ALL) == []


def test_exclude_the_highest_yields(p):
    d = pd.Timestamp("2019-06-28")
    h = p.history(d)
    assert dividends.dividend_growth()(d, ALL, h) == {"GROW": 0.5, "HIGH": 0.5}
    assert dividends.dividend_growth(exclude_yield=0.5)(d, ALL, h) == {"GROW": 1.0}
    assert dividends.trailing_yield(h, ["HIGH"])["HIGH"] == pytest.approx(0.09, abs=0.002)
    with pytest.raises(ValueError):
        dividends.dividend_growth(exclude_yield=1.0)


def test_backtest_holds_the_growers(p):
    r = backtest.run(p, dividends.dividend_growth(), start="2019-01-01", costs=zero_cost(), freq="Q",
                     fractional=True, name="dg")
    held = {t for w in r.targets.values() for t in w}
    assert held == {"GROW", "HIGH"}
    assert r.dividends > 0


def test_name():
    assert dividends.name() == "dividend growth 10y"
    assert dividends.name(10, 0.25) == "dividend growth 10y, top 25% yield out"
