from datetime import date

import numpy as np
import pandas as pd

from factor import coverage, prices, universe


def yahoo_frame(start, end, close=100.0, dividend_on=None):
    idx = pd.bdate_range(start, end, name="Date")
    f = pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close,
                      "Adj Close": close, "Volume": 1000, "Dividends": 0.0, "Stock Splits": 0.0}, index=idx)
    if dividend_on:
        f.loc[pd.Timestamp(dividend_on), "Dividends"] = 0.5
    return f


HISTORY = {   # what a fake Yahoo knows: no Enron, no Alexander & Alexander (AAL is American Airlines)
    "AAPL": ("1995-12-01", "2026-12-30"), "MSFT": ("1995-12-01", "2026-12-30"),
    "BF-B": ("1995-12-01", "2026-12-30"), "BRK-B": ("1996-05-09", "2026-12-30"),
    "XOM": ("1995-12-01", "2026-12-30"), "GM": ("2010-11-18", "2026-12-30"),
    "AAL": ("2005-09-27", "2026-12-30"), "TWTR": ("2013-11-07", "2022-10-27"), "SPY": ("1995-12-01", "2026-12-30"),
    "META": ("2012-05-18", "2026-12-30"), "WM": ("1995-12-01", "2026-12-30"),     # Waste Management
}


def fake_yahoo(calls):
    def fetch(symbols, start):
        calls.append(list(symbols))
        return {s: yahoo_frame(*HISTORY[s], dividend_on="2020-06-05") for s in symbols if s in HISTORY}
    return fetch


def test_tidy_keeps_close_and_dividends():
    df = prices.tidy(yahoo_frame("2020-06-01", "2020-06-10", dividend_on="2020-06-05"))
    assert list(df.columns) == prices.COLUMNS
    assert df.loc[df["date"] == "2020-06-05", "dividends"].item() == 0.5 and df["splits"].eq(0).all()
    raw = yahoo_frame("2020-06-01", "2020-06-03")
    raw.loc[raw.index[1], "Close"] = np.nan                             # a day without a price is dropped
    assert len(prices.tidy(raw)) == 2


def test_download_stores_skips_and_remembers_missing(tmp_path, sample):
    tickers = [x for x in universe.ever_members(sample) if universe.priceable(x)] + ["SPY"]
    calls = []
    got, lost = prices.download(tickers, tmp_path, fetch=fake_yahoo(calls), pause=0, echo=lambda x: None)
    assert sorted(lost) == ["ENE"] and "BRK.B" in got and "SPY" in got
    assert calls[0].count("BRK-B") == 1                                 # Yahoo's spelling
    assert prices.load(tmp_path, "BRK.B")["date"].min() == pd.Timestamp("1996-05-09")
    assert list(prices.missing(tmp_path)["ticker"]) == ["ENE"]
    calls.clear()                                                        # second run: nothing to do
    got, lost = prices.download(tickers, tmp_path, fetch=fake_yahoo(calls), pause=0, echo=lambda x: None)
    assert got == [] and lost == [] and calls == []
    got, _ = prices.download(["AAPL"], tmp_path, refresh=True, fetch=fake_yahoo(calls), pause=0,
                             echo=lambda x: None)
    assert got == ["AAPL"]


def test_a_failed_batch_is_reported_and_skipped(tmp_path):
    def boom(symbols, start):
        raise ConnectionError("rate limited")
    lines = []
    got, lost = prices.download(["AAPL"], tmp_path, fetch=boom, pause=0, echo=lines.append)
    assert got == lost == [] and any("rate limited" in x for x in lines)
    assert prices.missing(tmp_path).empty                               # not marked missing: retried next run


def test_coverage_finds_the_survivorship_gap(tmp_path, sample):
    t = sample
    prices.download([x for x in universe.ever_members(t) if universe.priceable(x)] + ["SPY"], tmp_path,
                    fetch=fake_yahoo([]), pause=0, echo=lambda x: None)
    table = coverage.monthly(t, tmp_path, start="1996-01-01", end="2024-08-31")
    row = table[table["date"] == date(2000, 6, 30)].iloc[0]
    # no prices for Enron, the old GM (Yahoo's GM listed in 2010) or Washington Mutual (WM is Waste Management)
    assert row["members"] == 8 and row["covered"] == 5 and row["missing"] == "ENE,GM,WM@20080930"
    y = coverage.yearly(table)
    assert y.loc[2000, "share"] < 1 and y.loc[2015, "lowest"] == 1.0
    assert coverage.first_good_year(table) == 2010       # old GM left in mid-2009: from 2010 on, all covered
    iv = coverage.intervals(t, tmp_path).set_index(["ticker", "start"])
    assert iv.loc[("ENE", date(1996, 1, 2)), "status"] == "none"
    assert iv.loc[("AAL", date(1996, 1, 2)), "status"] == "none"            # the reused ticker's first company
    assert iv.loc[("FB", date(2013, 12, 23)), "status"] == "full"           # priced with META's history
    assert iv.loc[("WM", date(1998, 12, 9)), "status"] == "none"            # Washington Mutual, not WM's data
    assert iv.loc[("AAL", date(2015, 3, 23)), "status"] == "full"
    assert iv.loc[("GM", date(1996, 1, 2)), "status"] == "none"             # old GM: Yahoo has only the new one
    assert iv.loc[("BRK.B", date(2010, 2, 16)), "status"] == "full"
    assert iv.loc[("TWTR", date(2018, 6, 7)), "status"] == "full"           # stopped a few days before it left
