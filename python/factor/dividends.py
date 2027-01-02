"""Dividend growth: companies that raised their dividend every year for ten years.

At a rebalance date, a member qualifies if its dividends, summed per calendar year by ex-date, rose
in each of the last ``years`` **complete** calendar years (a year counts once its 31 December is on or
before the date). That takes ``years + 1`` years of dividends, all above zero, and prices from the start
of the first one: a company that listed later has no history, not a history of zeros.

Only dividends known at the date are used (ex-dates up to that day's close), so the rule could have
been applied at the time. Dividends are on today's split basis (Yahoo and ``tiingo.tidy``), so a split
is not a cut.

Summing by calendar year is strict in one way: a payment that slips from late December into January
makes one year look short and the next one long, and the company drops out for a while. A special
dividend does the same. Both only ever exclude a company, never add one.

The basket is equally weighted. ``exclude_yield`` drops the highest-yielding share of the qualifiers
(yield = the last 12 months of dividends over the price), like Vanguard's VIG, which leaves out the
top 25%: a very high yield often means the market expects a cut.
"""
from __future__ import annotations

import pandas as pd

from factor.backtest import Strategy
from factor.panel import Panel

YEARS = 10


def yearly(history: Panel, members: list) -> pd.DataFrame:
    """Dividends per complete calendar year (rows) and member (columns), as known at the last date."""
    on = history.dates[-1]
    cols = [t for t in members if t in history.dividends.columns]
    divs = history.dividends[cols]
    totals = divs.groupby(divs.index.year).sum()
    complete = [y for y in totals.index if pd.Timestamp(year=y, month=12, day=31) <= on]
    return totals.loc[complete]


def growers(history: Panel, members: list, years: int = YEARS) -> list[str]:
    """The members whose yearly dividend rose in each of the last ``years`` complete years."""
    totals = yearly(history, members)
    if len(totals) < years + 1:
        return []
    window = totals.iloc[-(years + 1):]
    first_year = int(window.index[0])
    # prices from the first weeks of the first year: the zeros before a listing are not dividends
    start = history.close.loc[:pd.Timestamp(year=first_year, month=1, day=31), window.columns]
    listed = start.notna().any() if len(start) else pd.Series(False, index=window.columns)
    positive = (window > 0).all()
    rising = (window.diff().iloc[1:] > 1e-9).all()
    ok = positive & rising & listed
    return sorted(ok[ok].index)


def trailing_yield(history: Panel, names: list, days: int = 252) -> pd.Series:
    """The last ``days`` trading days of dividends over the latest close."""
    if not names:
        return pd.Series(dtype=float)
    paid = history.dividends[names].iloc[-days:].sum()
    return (paid / history.close[names].iloc[-1]).dropna()


def dividend_growth(years: int = YEARS, exclude_yield: float = 0.0) -> Strategy:
    """Equal weights in the growers; ``exclude_yield=0.25`` leaves out the highest-yielding quarter."""
    if not 0 <= exclude_yield < 1:
        raise ValueError("exclude_yield is a share between 0 and 1")

    def strategy(d, members, history):
        names = growers(history, members, years)
        if exclude_yield and names:
            y = trailing_yield(history, names).sort_values(kind="stable")
            keep = len(y) - int(len(y) * exclude_yield)
            names = sorted(y.index[:keep])
        return {t: 1.0 / len(names) for t in names} if names else {}
    return strategy


def name(years: int = YEARS, exclude_yield: float = 0.0) -> str:
    base = f"dividend growth {years}y"
    return f"{base}, top {exclude_yield:.0%} yield out" if exclude_yield else base
