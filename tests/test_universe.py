from datetime import date

import pandas as pd
import pytest

from factor import universe


def test_download_and_load(tmp_path, sample_csv, changes_csv):
    seen = []

    def fetch(url):
        seen.append(url)
        return changes_csv if "changes" in url else sample_csv
    out = universe.download(tmp_path, fetch=fetch)
    assert out == tmp_path / "universe" / universe.FILE
    assert seen == [universe.SOURCE_URL, universe.CHANGES_URL]
    assert all(universe.SOURCE_COMMIT in u for u in seen)              # pinned, not "master"
    t = universe.load(tmp_path)
    assert list(t.columns) == ["ticker", "company", "start", "end", "series"] and len(t) == 17
    assert "fja05680" in (tmp_path / "universe" / "SOURCE.txt").read_text()


def test_load_says_what_to_run(tmp_path):
    with pytest.raises(FileNotFoundError, match="python -m factor universe"):
        universe.load(tmp_path)


def test_members_on_a_date(sample):
    assert universe.members(sample, "2000-06-30") == ["AAPL", "BF.B", "ENE", "GM", "MSFT", "WM", "WM@20080930",
                                                      "XOM"]
    # Enron's end date is its first day out: a member on the 29th, not on the 30th
    assert "ENE" in universe.members(sample, "2001-11-29") and "ENE" not in universe.members(sample, "2001-11-30")
    # GM left in 2009 (bankruptcy) and came back in 2013
    assert "GM" not in universe.members(sample, "2011-01-03") and "GM" in universe.members(sample, "2014-01-02")


def test_a_rename_keeps_one_series():
    t = universe.parse(
        "ticker,company,start_date,end_date\nFB,Facebook,2013-12-23,2022-06-09\nMETA,Meta Platforms,2022-06-09,\n",
        "date,action,ticker,company,reason,related\n2022-06-09,remove,FB,Facebook,rename,META\n"
        "2022-06-09,add,META,Meta Platforms,rename,FB\n")
    assert list(t["series"]) == ["META", "META"]
    assert universe.members(t, "2020-01-02") == ["META"]                # Facebook's years use META's prices
    without = universe.parse("ticker,company,start_date,end_date\nFB,Facebook,2013-12-23,2022-06-09\n")
    assert list(without["series"]) == ["FB"]


def test_a_reused_ticker_is_split_between_companies(sample):
    s = sample.set_index(["ticker", "start"])["series"]
    assert s[("AAL", pd.Timestamp("1996-01-02"))] == "AAL@19970115"      # Alexander & Alexander
    assert s[("AAL", pd.Timestamp("2015-03-23"))] == "AAL"               # American Airlines keeps it
    # Washington Mutual was WAMU, then WM until 2008; Waste Management (WMI) has been WM since 2009
    assert s[("WAMU", pd.Timestamp("1997-07-02"))] == s[("WM", pd.Timestamp("1998-12-09"))] == "WM@20080930"
    assert s[("WMI", pd.Timestamp("1998-07-17"))] == s[("WM", pd.Timestamp("2009-08-05"))] == "WM"
    assert not universe.priceable("WM@20080930") and universe.priceable("WM")


def test_ever_members(sample):
    assert universe.ever_members(sample, start="2010-01-01") == ["AAL", "AAPL", "BF.B", "BRK.B", "GM", "META",
                                                                 "MSFT", "TWTR", "WM", "XOM"]
    assert "ENE" in universe.ever_members(sample) and "ENE" not in universe.ever_members(sample, start="2002-01-01")


def test_yahoo_symbols():
    assert universe.yahoo_symbol("BRK.B") == "BRK-B" and universe.yahoo_symbol("aapl") == "AAPL"


def test_as_of(sample):
    assert universe.as_of(sample) == date(2024, 9, 23)


def test_bad_files_are_refused():
    with pytest.raises(ValueError, match="no"):
        universe.parse("symbol,when\nAAPL,2020-01-01\n")
    with pytest.raises(ValueError, match="end before they start"):
        universe.parse("ticker,company,start_date,end_date\nX,X Corp,2020-01-10,2020-01-01\n")
    assert pd.isna(universe.parse("ticker,company,start_date,end_date\nX,X,2020-01-01,\n")["end"][0])
