from datetime import date

import pandas as pd
import pytest

from factor import universe


def test_download_and_load(tmp_path, sample_csv):
    seen = []
    out = universe.download(tmp_path, fetch=lambda url: seen.append(url) or sample_csv)
    assert out == tmp_path / "universe" / universe.FILE and seen == [universe.SOURCE_URL]
    assert universe.SOURCE_COMMIT in seen[0]                        # pinned, not "master"
    t = universe.load(tmp_path)
    assert list(t.columns) == ["ticker", "company", "start", "end"] and len(t) == 11
    assert "fja05680" in (tmp_path / "universe" / "SOURCE.txt").read_text()


def test_load_says_what_to_run(tmp_path):
    with pytest.raises(FileNotFoundError, match="python -m factor universe"):
        universe.load(tmp_path)


def test_members_on_a_date(sample_csv):
    t = universe.parse(sample_csv)
    assert universe.members(t, "2000-06-30") == ["AAPL", "BF.B", "ENE", "GM", "MSFT", "XOM"]
    # Enron's end date is its first day out: a member on the 29th, not on the 30th
    assert "ENE" in universe.members(t, "2001-11-29") and "ENE" not in universe.members(t, "2001-11-30")
    # GM left in 2009 (bankruptcy) and came back in 2013 as a new company: two intervals
    assert "GM" not in universe.members(t, "2011-01-03") and "GM" in universe.members(t, "2014-01-02")


def test_a_reused_ticker_is_two_companies(sample_csv):
    t = universe.parse(sample_csv)
    aal = t[t["ticker"] == "AAL"]
    assert list(aal["company"]) == ["Alexander & Alexander Services", "American Airlines Group"]
    assert "AAL" in universe.members(t, "1996-06-03") and "AAL" not in universe.members(t, "2005-06-01")


def test_ever_members(sample_csv):
    t = universe.parse(sample_csv)
    assert universe.ever_members(t, start="2010-01-01") == ["AAL", "AAPL", "BF.B", "BRK.B", "GM", "MSFT",
                                                              "TWTR", "XOM"]
    assert "ENE" in universe.ever_members(t) and "ENE" not in universe.ever_members(t, start="2002-01-01")


def test_yahoo_symbols():
    assert universe.yahoo_symbol("BRK.B") == "BRK-B" and universe.yahoo_symbol("aapl") == "AAPL"


def test_as_of(sample_csv):
    assert universe.as_of(universe.parse(sample_csv)) == date(2024, 9, 23)


def test_bad_files_are_refused():
    with pytest.raises(ValueError, match="no"):
        universe.parse("symbol,when\nAAPL,2020-01-01\n")
    with pytest.raises(ValueError, match="end before they start"):
        universe.parse("ticker,company,start_date,end_date\nX,X Corp,2020-01-10,2020-01-01\n")
    assert pd.isna(universe.parse("ticker,company,start_date,end_date\nX,X,2020-01-01,\n")["end"][0])
