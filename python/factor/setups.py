"""Entry and exit signals for ``swing``: each function turns the price panel into a ``Setup``.

All signals are computed at the close from that close and earlier ones (rolling windows, no
look-ahead); the engine trades them at the next open. ``members`` is the daily membership mask, used
where a rank needs the index members of that day.

* ``breakout``: a new ``days``-day closing high, above the ``trend``-day average. Ride the trend with
  a trailing stop; leave when the close falls under the trend average.
* ``pullback``: above the ``trend``-day average, a short dip (2-day RSI under ``oversold``). Sell the
  bounce (close above the 5-day average), or after ``max_days``.
* ``momentum_rank``: a stock in the top ``top`` members by 12-1 momentum can be bought; it leaves when
  it drops out of the top ``2 * top`` (the buffer keeps it from churning at the edge). After a stop it
  can be bought again the next day if it is still in the top.
* ``ma_cross``: the ``fast``-day average crosses above the ``slow``-day one; out on the cross back.
"""
from __future__ import annotations

from factor.momentum import LOOKBACK, SKIP
from factor.panel import Panel
from factor.swing import Exits, Setup, rsi, sma


def breakout(p: Panel, members=None, days: int = 50, trend: int = 200) -> Setup:
    c = p.close
    high = c.shift(1).rolling(days, min_periods=days).max()
    avg = sma(c, trend)
    entry = (c > high) & (c > avg)
    return Setup(f"breakout {days}d", entry, c / avg - 1, c < avg,
                 Exits(stop_atr=2.0, trail_atr=3.0, target_atr=0.0, max_days=0))


def pullback(p: Panel, members=None, trend: int = 200, oversold: float = 10.0) -> Setup:
    c = p.close
    r = rsi(c, 2)
    entry = (c > sma(c, trend)) & (r < oversold)
    return Setup(f"pullback rsi2<{oversold:g}", entry, -r, c > sma(c, 5),
                 Exits(stop_atr=3.0, trail_atr=0.0, target_atr=0.0, max_days=10))


def momentum_rank(p: Panel, members=None, top: int = 50) -> Setup:
    tr = p.total_return
    score = tr.shift(SKIP) / tr.shift(LOOKBACK) - 1
    if members is not None:
        score = score.where(members.reindex(index=score.index, columns=score.columns).fillna(False))
    rank = score.rank(axis=1, ascending=False)
    return Setup(f"momentum rank top {top}", rank <= top, score, ~(rank <= 2 * top),
                 Exits(stop_atr=3.0, trail_atr=0.0, target_atr=0.0, max_days=0))


def ma_cross(p: Panel, members=None, fast: int = 50, slow: int = 200) -> Setup:
    c = p.close
    f, s = sma(c, fast), sma(c, slow)
    above = f > s
    entry = above & ~above.shift(1, fill_value=False)
    return Setup(f"ma cross {fast}/{slow}", entry, f / s - 1, f < s,
                 Exits(stop_atr=3.0, trail_atr=0.0, target_atr=0.0, max_days=0))


SETUPS = {"breakout": breakout, "pullback": pullback, "momentum": momentum_rank, "cross": ma_cross}


def make(name: str, p: Panel, members=None) -> Setup:
    if name not in SETUPS:
        raise ValueError(f"unknown setup {name!r}; one of {', '.join(SETUPS)}")
    return SETUPS[name](p, members)

