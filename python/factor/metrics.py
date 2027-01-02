"""Headline numbers of a backtest, and how it compares with the benchmark."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from intraday.backtest.metrics import attribution, max_drawdown

from factor.backtest import Result

DAYS = 252


def summary(r: Result, benchmark: Result | None = None) -> dict:
    """Growth, risk and costs of ``r``; with a benchmark, beta, alpha and the difference in growth."""
    v, ret = r.daily["value"], r.returns
    years = max((v.index[-1] - v.index[0]).days / 365.25, 1e-9)
    total = v.iloc[-1] / r.capital - 1
    cagr = (v.iloc[-1] / r.capital) ** (1 / years) - 1
    vol = ret.std(ddof=1) * math.sqrt(DAYS)
    sharpe = ret.mean() / ret.std(ddof=1) * math.sqrt(DAYS) if ret.std(ddof=1) > 0 else math.nan
    traded = r.trades.loc[r.trades["reason"] == "rebalance"] if len(r.trades) else r.trades
    turnover = float((traded["qty"].abs() * traded["price"]).sum()) / v.mean() / years if len(traded) else 0.0
    out = {
        "start": v.index[0].date(), "end": v.index[-1].date(), "years": round(years, 1),
        "total_return": total, "cagr": cagr, "volatility": vol, "sharpe": sharpe,
        "max_drawdown": max_drawdown(v), "worst_year": _worst_year(v),
        "avg_positions": float(r.daily["positions"].mean()),
        "turnover_per_year": turnover, "commission": r.commission,
        "dividends_after_tax": r.dividends, "dividend_tax": r.dividend_tax, "final_value": float(v.iloc[-1]),
    }
    if benchmark is not None:
        a = attribution(ret, benchmark.returns)
        b = benchmark.daily["value"]
        b_cagr = (b.iloc[-1] / benchmark.capital) ** (1 / years) - 1
        out.update(beta=a["beta"], alpha_per_year=a["alpha"] * DAYS, correlation=a["correlation"],
                   excess_cagr=cagr - b_cagr)
    return out


def _worst_year(value: pd.Series) -> float:
    yearly = value.groupby(value.index.year).last()
    start = value.iloc[0]
    rets = yearly / np.r_[start, yearly.to_numpy()[:-1]] - 1
    return float(rets.min()) if len(rets) else math.nan


def yearly_returns(*results: Result) -> pd.DataFrame:
    """Each result's return per calendar year, side by side."""
    cols = {}
    for r in results:
        v = r.daily["value"]
        y = v.groupby(v.index.year).last()
        cols[r.name] = y / np.r_[r.capital, y.to_numpy()[:-1]] - 1
    return pd.DataFrame(cols)


def window(r: Result, start) -> Result:
    """``r`` seen from ``start`` on, as if it had begun there with the value it had the day before.

    For reporting a sub-period of one run (e.g. the years with full data) without running it again.
    Commission counts the trades in the window; dividends are not split by date, so they show as NaN.
    """
    start = pd.Timestamp(start)
    before = r.daily.loc[r.daily.index < start]
    daily = r.daily.loc[r.daily.index >= start].copy()
    if daily.empty:
        raise ValueError(f"{r.name}: nothing from {start.date()} on")
    capital = float(before["value"].iloc[-1]) if len(before) else r.capital
    daily.iloc[0, daily.columns.get_loc("ret")] = daily["value"].iloc[0] / capital - 1
    trades = r.trades.loc[pd.to_datetime(r.trades["date"]) >= start] if len(r.trades) else r.trades
    return Result(r.name, daily, trades, {d: w for d, w in r.targets.items() if d >= start},
                  float("nan"), float("nan"), float(trades["commission"].sum()) if len(trades) else 0.0, capital)


def table(results: list[Result], benchmark: Result) -> pd.DataFrame:
    """One row per result (benchmark first) with the headline numbers."""
    rows = {benchmark.name: summary(benchmark, benchmark)}
    rows.update({r.name: summary(r, benchmark) for r in results})
    return pd.DataFrame(rows).T
