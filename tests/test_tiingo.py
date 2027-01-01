import pandas as pd
import pytest

from factor import prices, tiingo, universe


def rows(start, end, close=100.0, split_on=None, div_on=None):
    out = []
    for d in pd.bdate_range(start, end):
        r = {"date": f"{d.date()}T00:00:00.000Z", "open": close, "high": close, "low": close, "close": close,
             "volume": 1000, "adjClose": close, "divCash": 0.0, "splitFactor": 1.0}
        if split_on and d >= pd.Timestamp(split_on):
            r.update(open=close / 2, high=close / 2, low=close / 2, close=close / 2, volume=2000)
            if d == pd.Timestamp(split_on):
                r["splitFactor"] = 2.0
        if div_on and d == pd.Timestamp(div_on):
            r["divCash"] = 1.0
        out.append(r)
    return out


def test_tidy_puts_prices_and_dividends_on_todays_split_basis():
    df = tiingo.tidy(rows("2020-01-01", "2020-01-31", split_on="2020-01-15", div_on="2020-01-08"))
    assert list(df.columns) == prices.COLUMNS
    assert df["close"].eq(50.0).all()                          # no jump at the split: history halved
    assert df.loc[df["date"] == "2020-01-08", "dividends"].item() == 0.5
    assert df.loc[df["date"] == "2020-01-15", "splits"].item() == 2.0 and df["splits"].sum() == 2.0
    assert df.loc[df["date"] == "2020-01-02", "volume"].item() == 2000


def test_fits_rejects_another_companys_prices(sample):
    win = tiingo.windows(sample)
    enron = tiingo.tidy(rows("1996-01-01", "2001-12-31"))
    assert tiingo.fits(enron, "ENE", win.loc["ENE"])[0]
    later_company = tiingo.tidy(rows("2015-01-01", "2026-12-30"))          # a new ENE, long after Enron
    ok, why = tiingo.fits(later_company, "ENE", win.loc["ENE"])
    assert not ok and why.startswith("mismatch")
    waste = tiingo.tidy(rows("1996-01-01", "2026-12-30"))                  # WM today is Waste Management
    ok, why = tiingo.fits(waste, "WM@20080930", win.loc["WM@20080930"])
    assert not ok and "another company" in why
    wamu = tiingo.tidy(rows("1996-01-01", "2008-10-15"))                   # Washington Mutual's own history
    assert tiingo.fits(wamu, "WM@20080930", win.loc["WM@20080930"])[0]
    assert tiingo.tiingo_symbol("WM@20080930") == "WM" and tiingo.tiingo_symbol("BRK.B") == "BRK-B"


def test_fill_stores_what_fits_and_logs_everything(tmp_path, sample):
    calls, pauses = [], []
    answers = {"ENE": rows("1996-01-01", "2001-12-31"), "WM": rows("1996-01-01", "2026-12-30")}

    def fetch(symbol, start):
        calls.append(symbol)
        if symbol not in answers:
            raise tiingo.NotFound(symbol)
        return answers[symbol]
    counts = tiingo.fill(sample, tmp_path, since="1996-01-01", fetch=fetch, sleep=pauses.append,
                         echo=lambda x: None)
    assert prices.load(tmp_path, "ENE") is not None                        # Enron now has prices
    assert prices.load(tmp_path, "WM@20080930") is None                    # Waste Management's refused
    assert prices.load(tmp_path, "WM") is not None                         # ...but fits Waste Management
    assert counts["stored"] == 2 and counts["mismatch"] >= 1 and counts["not found"] >= 1
    log = tiingo.log(tmp_path).set_index("series")
    assert log.loc["ENE", "status"] == "stored" and log.loc["WM@20080930", "status"].startswith("mismatch")
    assert pauses and all(p == pytest.approx(75.0) for p in pauses)       # 48 an hour
    calls.clear()
    tiingo.fill(sample, tmp_path, since="1996-01-01", fetch=fetch, sleep=pauses.append, echo=lambda x: None)
    assert calls == []                                                      # everything already tried


def test_fill_stops_at_the_rate_limit_and_carries_on_later(tmp_path, sample):
    def limited(symbol, start):
        raise tiingo.RateLimited("hourly limit")
    lines = []
    counts = tiingo.fill(sample, tmp_path, since="1996-01-01", fetch=limited, sleep=lambda s: None,
                         echo=lines.append)
    assert counts == {} and any("limit reached" in x for x in lines)
    assert tiingo.todo(sample, tmp_path, since="1996-01-01")               # nothing marked as tried


def test_no_token_says_how_to_set_it(monkeypatch):
    monkeypatch.delenv("TIINGO_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="setx TIINGO_API_KEY"):
        tiingo.token()
    assert universe.priceable("ENE")
