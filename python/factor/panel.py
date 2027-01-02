"""The stored prices as side-by-side tables on one trading calendar.

``Panel`` holds, for every ticker, the close, the open and the dividends on the benchmark's trading
days (SPY's), and a total-return index (close plus reinvested dividends, before tax) for ranking.
A ticker's columns are empty outside the dates Yahoo has for it: nothing is filled forward past the
last real price, so a stock that stopped trading is seen as stopped, not as flat.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from factor import prices


@dataclass
class Panel:
    close: pd.DataFrame          # date x ticker, split-adjusted close
    open: pd.DataFrame           # date x ticker
    dividends: pd.DataFrame      # date x ticker, cash per share on the ex-date (0 where none)
    total_return: pd.DataFrame   # date x ticker, growth of 1 with dividends reinvested (before tax)
    high: pd.DataFrame | None = None     # date x ticker (for stops and targets inside the day)
    low: pd.DataFrame | None = None

    @property
    def dates(self) -> pd.DatetimeIndex:
        return self.close.index

    @property
    def last_date(self) -> pd.Series:
        """Each ticker's last date with a price."""
        return self.close.apply(pd.Series.last_valid_index)

    def history(self, on, days: int | None = None) -> Panel:
        """The panel up to and including ``on`` (what was known at that day's close), optionally the last ``days``."""
        return self._rows(slice(None, pd.Timestamp(on)), days)

    def _rows(self, sl, days=None) -> Panel:
        def cut(f):
            if f is None:
                return None
            f = f.loc[sl]
            return f.iloc[-days:] if days is not None else f
        return Panel(cut(self.close), cut(self.open), cut(self.dividends), cut(self.total_return),
                     cut(self.high), cut(self.low))


def total_return_index(close: pd.DataFrame, dividends: pd.DataFrame) -> pd.DataFrame:
    """Growth of 1 with each dividend reinvested at the close of its ex-date: prod((close + div) / previous close)."""
    daily = (close + dividends.fillna(0.0)) / close.shift(1)
    daily = daily.where(close.notna() & close.shift(1).notna())
    growth = daily.fillna(1.0).cumprod()
    return growth.where(close.notna())


def build(frames: dict[str, pd.DataFrame], calendar: pd.DatetimeIndex | None = None,
          benchmark: str = "SPY") -> Panel:
    """A panel from per-ticker frames (prices.load format). The calendar defaults to the benchmark's dates."""
    frames = {t: f for t, f in frames.items() if f is not None and len(f)}
    if calendar is None:
        if benchmark not in frames:
            raise ValueError(f"no {benchmark} prices: the calendar comes from the benchmark")
        calendar = pd.DatetimeIndex(frames[benchmark]["date"]).sort_values()
    cols = {}
    for name in ("close", "open", "dividends", "high", "low"):
        cols[name] = pd.DataFrame({t: f.set_index("date")[name] for t, f in frames.items()}).reindex(calendar)
    cols["dividends"] = cols["dividends"].where(cols["close"].notna(), np.nan).fillna(0.0)
    tri = total_return_index(cols["close"], cols["dividends"])
    return Panel(cols["close"], cols["open"], cols["dividends"], tri, cols["high"], cols["low"])


def load(root, tickers, start=None, end=None, benchmark: str = "SPY") -> Panel:
    """The panel of the stored prices for ``tickers`` (and the benchmark), between ``start`` and ``end``."""
    names = list(dict.fromkeys([*tickers, benchmark]))
    frames = {t: prices.load(root, t) for t in names}
    p = build(frames, benchmark=benchmark)
    return p._rows(slice(pd.Timestamp(start) if start else None, pd.Timestamp(end) if end else None))
