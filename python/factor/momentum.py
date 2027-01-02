"""12-1 momentum: buy the stocks that rose most over the past year, leaving out the last month.

The signal (Jegadeesh and Titman, 1993) for each stock, at a rebalance date's close::

    score = total_return[t - skip] / total_return[t - lookback] - 1

with ``lookback`` = 252 trading days (12 months) and ``skip`` = 21 (1 month). The last month is left
out because over a few weeks stocks tend to *reverse* (a short-term effect that works against momentum).
Total return (dividends reinvested) is used, so a high-dividend stock isn't penalised for its ex-dates.

Only the index members of that day that have prices over the whole lookback qualify (a stock that joined
the market less than a year ago has no score). The top names get equal weights; the *bottom* names are
kept as a check: if the signal means anything, the top should beat the bottom over the years.

The parameters are the textbook ones, fixed in advance rather than picked from these data, so there is
nothing to fit and no walk-forward is needed. ``grid`` shows how much the result depends on them.
"""
from __future__ import annotations

import pandas as pd

from factor.backtest import Strategy
from factor.panel import Panel

LOOKBACK = 252          # trading days in 12 months
SKIP = 21               # trading days in 1 month
TOP = 50                # a tenth of the S&P 500


def scores(history: Panel, members: list, lookback: int = LOOKBACK, skip: int = SKIP) -> pd.Series:
    """Each member's return from ``lookback`` to ``skip`` trading days ago (NaN-free; sorted best first)."""
    if skip >= lookback:
        raise ValueError("skip must be shorter than lookback")
    tr = history.total_return
    if len(tr) <= lookback:
        return pd.Series(dtype=float)
    cols = [t for t in members if t in tr.columns]
    now = tr[cols].iloc[-1 - skip]
    then = tr[cols].iloc[-1 - lookback]
    # the stock must also trade today: a price that stopped inside the window would be scored on stale data
    alive = tr[cols].iloc[-1].notna()
    s = (now / then - 1).where(alive).dropna()
    return s.sort_values(ascending=False, kind="stable")


def momentum(top: int = TOP, lookback: int = LOOKBACK, skip: int = SKIP, side: str = "top") -> Strategy:
    """Equal weights in the ``top`` best-scored members (``side="bottom"``: the worst, for the check)."""
    if side not in ("top", "bottom"):
        raise ValueError("side is 'top' or 'bottom'")

    def strategy(d, members, history):
        s = scores(history, members, lookback, skip)
        if s.empty:
            return {}
        picked = s.index[:top] if side == "top" else s.index[::-1][:top]
        return {t: 1.0 / len(picked) for t in picked}
    return strategy


def name(top: int = TOP, lookback: int = LOOKBACK, skip: int = SKIP, side: str = "top") -> str:
    months, gap = round(lookback / 21), round(skip / 21)
    return f"momentum {months}-{gap}, {side} {top}"
