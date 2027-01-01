"""The portfolio engine: rebalance on a schedule, hold through the nights, collect dividends.

On each rebalance date the strategy sees the market as of that day's close (the members of the index
that day, and prices up to that close) and returns target weights. The trades happen at the **next
trading day's open**: a signal never trades on the prices that produced it. Sells go first, then buys
with the cash they freed; whole shares only (``fractional=False``); a trade smaller than
``min_trade`` USD is skipped, which keeps a monthly rebalance from churning pennies.

Every day:

* **dividends** held at the ex-date are paid into cash, minus ``dividend_tax`` (the US withholds 10%
  from a Japanese resident; in a Japanese taxable account about 20% more is due on the rest, see
  ``TAX_JAPAN_TAXABLE``); capital gains tax is not modelled (it depends on when you sell, and NISA);
* a stock whose prices **stop** (acquired, delisted) is sold at its last close, with commission: the
  optimistic case for a bankruptcy, the usual one for an acquisition;
* the portfolio is valued at the close.

Costs are intraday-quant's moomoo fee models: commission per order and slippage on every fill.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from intraday.backtest.costs import CostModel, moomoo_basic

from factor import universe as universe_mod
from factor.panel import Panel

TAX_US_WITHHOLDING = 0.10                           # US tax withheld on dividends (Japan treaty rate)
TAX_JAPAN_TAXABLE = 0.10 + 0.90 * 0.20315           # plus Japan's 20.315% on the rest (no foreign tax credit)

Strategy = Callable[[pd.Timestamp, list, Panel], dict]


@dataclass
class Result:
    name: str
    daily: pd.DataFrame                     # date: value, cash, invested, ret, positions
    trades: pd.DataFrame                    # date, ticker, qty, price, commission, reason
    targets: dict = field(default_factory=dict)      # rebalance date -> {ticker: weight}
    dividends: float = 0.0                  # received, after tax
    dividend_tax: float = 0.0
    commission: float = 0.0
    capital: float = 0.0

    @property
    def returns(self) -> pd.Series:
        return self.daily["ret"]


def rebalance_dates(dates: pd.DatetimeIndex, freq: str = "M") -> list[pd.Timestamp]:
    """The last trading day of each month ("M"), quarter ("Q") or year ("Y") in ``dates``."""
    if freq not in ("M", "Q", "Y"):
        raise ValueError("freq is 'M', 'Q' or 'Y'")
    s = pd.Series(dates, index=dates)
    key = {"M": [dates.year, dates.month], "Q": [dates.year, dates.quarter], "Y": [dates.year]}[freq]
    return list(s.groupby(key).max())


def run(panel: Panel, strategy: Strategy, intervals: pd.DataFrame | None = None, start=None, end=None,
        capital: float = 100_000.0, costs: CostModel | None = None, freq: str = "M",
        dividend_tax: float = TAX_US_WITHHOLDING, fractional: bool = False, min_trade: float = 50.0,
        name: str = "strategy") -> Result:
    """Run ``strategy`` over the panel. ``intervals``: the index membership (None: every ticker qualifies)."""
    costs = costs or moomoo_basic()
    dates = panel.dates
    if start is not None:
        dates = dates[dates >= pd.Timestamp(start)]
    if end is not None:
        dates = dates[dates <= pd.Timestamp(end)]
    if len(dates) < 2:
        raise ValueError("fewer than two trading days in the period")
    signals = set(rebalance_dates(dates, freq)[:-1]) | {dates[0]}      # invest at the start, then on schedule
    last_date = panel.last_date
    close, open_, divs = panel.close, panel.open, panel.dividends

    cash, shares = float(capital), {}
    pending: dict | None = None
    trades, rows, targets = [], [], {}
    paid = taxed = fees = 0.0
    prev_value = float(capital)

    def trade(d, ticker, qty, price, reason):
        nonlocal cash, fees
        side = 1 if qty > 0 else -1
        fill = costs.fill_price(price, side)
        fee = costs.commission(fill, qty)
        cash -= qty * fill + fee
        fees += fee
        shares[ticker] = shares.get(ticker, 0.0) + qty
        if abs(shares[ticker]) < 1e-9:
            del shares[ticker]
        trades.append({"date": d, "ticker": ticker, "qty": qty, "price": fill, "commission": fee, "reason": reason})

    for i, d in enumerate(dates):
        # 1. yesterday's signal trades at today's open
        if pending is not None:
            px = {t: open_.at[d, t] if pd.notna(open_.at[d, t]) else close.at[d, t]
                  for t in set(shares) | set(pending) if t in close.columns}
            value = cash + sum(q * px[t] for t, q in shares.items() if pd.notna(px.get(t)))
            want = {}
            for t, w in pending.items():
                p = px.get(t)
                if p is None or not np.isfinite(p) or p <= 0 or w <= 0:
                    continue
                q = w * value / costs.fill_price(p, 1)
                want[t] = q if fractional else math.floor(q)
            for t in sorted(set(shares) | set(want), key=lambda x: want.get(x, 0) - shares.get(x, 0)):
                p = px.get(t)
                if p is None or not np.isfinite(p):
                    continue
                delta = want.get(t, 0.0) - shares.get(t, 0.0)
                if delta == 0 or (abs(delta * p) < min_trade and t in want and t in shares):
                    continue
                if delta > 0:                           # buys after the sells: keep within the cash left
                    fill = costs.fill_price(p, 1)
                    rough = max(cash / fill, 1e-9)
                    fee_rate = costs.commission(fill, rough) / (rough * fill) if cash > 0 else 0.0
                    affordable = cash / (fill * (1 + fee_rate + 1e-9))
                    delta = min(delta, affordable if fractional else math.floor(affordable))
                    if delta <= 0:
                        continue
                trade(d, t, delta, p, "rebalance")
            pending = None

        # 2. dividends at the ex-date, after tax
        for t, q in list(shares.items()):
            dv = divs.at[d, t] if t in divs.columns else 0.0
            if dv and q > 0:
                gross = q * dv
                cash += gross * (1 - dividend_tax)
                paid += gross * (1 - dividend_tax)
                taxed += gross * dividend_tax

        # 3. a stock whose prices stopped: sold at its last close
        for t in [t for t in shares if pd.notna(last_date.get(t)) and last_date[t] < d]:
            trade(d, t, -shares[t], float(close[t].loc[last_date[t]]), "delisted")

        # 4. value at the close
        held = {t: q * close.at[d, t] for t, q in shares.items()}
        invested = float(sum(v for v in held.values() if pd.notna(v)))
        value = cash + invested
        rows.append({"date": d, "value": value, "cash": cash, "invested": invested,
                     "ret": value / prev_value - 1 if i else value / capital - 1, "positions": len(shares)})
        prev_value = value

        # 5. the strategy decides on today's close; trades tomorrow
        if d in signals and i + 1 < len(dates):
            members = (universe_mod.members(intervals, d) if intervals is not None
                       else list(close.columns))
            tradable = [t for t in members if t in close.columns and pd.notna(close.at[d, t])]
            w = strategy(d, tradable, panel.history(d))
            w = {t: float(x) for t, x in w.items() if x and x > 0}
            total = sum(w.values())
            if total > 1 + 1e-9:
                w = {t: x / total for t, x in w.items()}
            targets[d] = w
            pending = w

    daily = pd.DataFrame(rows).set_index("date")
    return Result(name, daily, pd.DataFrame(trades, columns=["date", "ticker", "qty", "price", "commission",
                                                             "reason"]),
                  targets, paid, taxed, fees, capital)


# ---------------------------------------------------------------- simple strategies

def hold(ticker: str = "SPY") -> Strategy:
    """Everything in one ticker (the benchmark)."""
    def strategy(d, members, history):
        return {ticker: 1.0}
    return strategy


def equal_weight(max_names: int | None = None) -> Strategy:
    """The same weight in every member with a price (the index, equally weighted)."""
    def strategy(d, members, history):
        names = members[:max_names] if max_names else members
        return {t: 1.0 / len(names) for t in names} if names else {}
    return strategy
