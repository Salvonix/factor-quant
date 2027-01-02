"""Swing trading: buy a stock when its signal fires, hold it for days or weeks, sell on an exit rule.

Unlike ``backtest.run`` (a whole basket rebalanced on a schedule), every position here has its own life:

* **Entry.** After each close, the setup's ``entry`` signal picks candidates among that day's index
  members; the best ``score`` first fill the free slots (``Sizing.max_positions``). They are bought at
  the **next open**. Nothing is ever traded on the prices that produced its signal.
* **Size.** The number of shares risks ``Sizing.risk`` of the equity if the initial stop is hit
  (``(entry - stop) * shares = risk * equity``), capped at ``Sizing.max_weight`` of the equity and by
  the cash. Without a stop, each position is ``max_weight`` of the equity.
* **Exits** (``Exits``), checked every day, the first that applies wins:

  - *stop*: ``stop_atr`` ATRs below the entry price. Inside the day, a low at or under the stop sells
    at the stop; an **open already under it sells at the open** (a gap is not filled at the stop);
  - *trailing*: the stop rises to ``trail_atr`` ATRs under the highest close since entry, never falls;
  - *target*: ``target_atr`` ATRs above the entry price, the mirror of the stop (a gap up sells at the
    open). If the stop and the target are both inside one day's range, the stop is assumed first;
  - *time*: sold at the open after ``max_days`` trading days;
  - *signal*: sold at the next open when the setup's ``exit`` signal fires at a close;
  - *delisted*: a stock whose prices stop is sold at its last close.

ATR is the average true range over 14 days, known at the close before the trade. Costs, slippage and
the dividend tax are the same as in ``backtest``. Stops and targets are simulated orders on daily
bars: a real stop order can fill worse in a fast market, which the slippage only partly covers.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from intraday.backtest.costs import CostModel, moomoo_basic

from factor.backtest import TAX_US_WITHHOLDING, Result
from factor.panel import Panel

ATR_DAYS = 14


@dataclass
class Exits:
    stop_atr: float = 2.0       # initial stop, ATRs under the entry (0: none)
    trail_atr: float = 3.0      # trailing stop, ATRs under the highest close since entry (0: none)
    target_atr: float = 0.0     # take profit, ATRs over the entry (0: none)
    max_days: int = 0           # sell at the open after this many trading days (0: no limit)
    signal: bool = True         # sell when the setup's exit signal fires


@dataclass
class Sizing:
    risk: float = 0.01          # share of equity lost if the initial stop is hit
    max_positions: int = 10
    max_weight: float = 0.20    # largest position, as a share of equity


@dataclass
class Setup:
    """What a strategy provides: per day and ticker, whether to enter, in which order, and when to leave."""
    name: str
    entry: pd.DataFrame                    # bool, at the close
    score: pd.DataFrame                    # higher is bought first
    exit: pd.DataFrame | None = None       # bool, at the close
    exits: Exits = field(default_factory=Exits)   # the setup's own default exit rules


@dataclass
class SwingResult(Result):
    round_trips: pd.DataFrame | None = None      # one row per closed position


# ---------------------------------------------------------------- indicators (each uses only past data)

def sma(close: pd.DataFrame, days: int) -> pd.DataFrame:
    return close.rolling(days, min_periods=days).mean()


def atr(p: Panel, days: int = ATR_DAYS) -> pd.DataFrame:
    """Average true range: the mean of max(high - low, |high - previous close|, |low - previous close|)."""
    prev = p.close.shift(1)
    high = p.high if p.high is not None else p.close
    low = p.low if p.low is not None else p.close
    high, low = high.fillna(p.close), low.fillna(p.close)
    tr = pd.concat([(high - low), (high - prev).abs(), (low - prev).abs()]).groupby(level=0).max()
    tr = tr.reindex(p.close.index).where(p.close.notna())
    return tr.rolling(days, min_periods=days).mean()


def rsi(close: pd.DataFrame, days: int = 2) -> pd.DataFrame:
    """Wilder's relative strength index (0-100)."""
    change = close.diff()
    up = change.clip(lower=0).ewm(alpha=1 / days, adjust=False, min_periods=days).mean()
    down = (-change.clip(upper=0)).ewm(alpha=1 / days, adjust=False, min_periods=days).mean()
    out = 100 - 100 / (1 + up / down.replace(0, np.nan))
    return out.where(down != 0, 100.0).where(close.notna())


def membership(intervals: pd.DataFrame, dates: pd.DatetimeIndex, columns) -> pd.DataFrame:
    """True where the ticker (series) was an index member on that date."""
    name = "series" if "series" in intervals else "ticker"
    m = pd.DataFrame(False, index=dates, columns=list(columns))
    for _, row in intervals.iterrows():
        t = row[name]
        if t not in m.columns:
            continue
        end = row["end"] if pd.notna(row["end"]) else dates[-1] + pd.Timedelta(days=1)
        m.loc[(dates >= row["start"]) & (dates < end), t] = True
    return m


# ---------------------------------------------------------------- the engine

def run(panel: Panel, setup: Setup, members: pd.DataFrame | None = None, start=None, end=None,
        capital: float = 100_000.0, costs: CostModel | None = None, exits: Exits | None = None,
        sizing: Sizing | None = None, dividend_tax: float = TAX_US_WITHHOLDING, name: str | None = None
        ) -> SwingResult:
    """Replay ``setup`` day by day. ``members``: the membership mask (None: every ticker qualifies)."""
    costs = costs or moomoo_basic()
    exits = exits or setup.exits
    sizing = sizing or Sizing()
    cols = list(panel.close.columns)
    dates = panel.dates
    first = 0 if start is None else int(dates.searchsorted(pd.Timestamp(start)))
    last = len(dates) if end is None else int(dates.searchsorted(pd.Timestamp(end), side="right"))
    if last - first < 2:
        raise ValueError("fewer than two trading days in the period")

    def grid(f, fill=np.nan):
        return (f.reindex(index=dates, columns=cols) if f is not None else pd.DataFrame(fill, dates, cols)
                ).to_numpy(dtype=float)
    C, OPEN = grid(panel.close), grid(panel.open)
    H = grid(panel.high) if panel.high is not None else C
    L = grid(panel.low) if panel.low is not None else C
    DIV = np.nan_to_num(grid(panel.dividends))
    ATR = grid(atr(panel))
    ENTRY = setup.entry.reindex(index=dates, columns=cols).fillna(False).to_numpy(dtype=bool)
    SCORE = grid(setup.score)
    EXIT = (setup.exit.reindex(index=dates, columns=cols).fillna(False).to_numpy(dtype=bool)
            if setup.exit is not None else np.zeros_like(ENTRY))
    MEM = (members.reindex(index=dates, columns=cols).fillna(False).to_numpy(dtype=bool)
           if members is not None else np.ones_like(ENTRY))
    valid = ~np.isnan(C)
    last_valid = np.where(valid.any(0), len(dates) - 1 - np.argmax(valid[::-1], axis=0), -1)

    cash = float(capital)
    pos: dict[int, dict] = {}
    pending_in: list[int] = []
    pending_out: dict[int, str] = {}
    fills, trips, rows = [], [], []
    paid = taxed = fees = 0.0
    prev_value = float(capital)

    def fill(i, j, qty, price, reason):
        nonlocal cash, fees
        px = costs.fill_price(price, 1 if qty > 0 else -1)
        fee = costs.commission(px, qty)
        cash -= qty * px + fee
        fees += fee
        fills.append({"date": dates[i], "ticker": cols[j], "qty": qty, "price": px, "commission": fee,
                      "reason": reason})
        return px, fee

    def close_position(i, j, price, reason):
        p = pos.pop(j)
        px, fee = fill(i, j, -p["qty"], price, reason)
        cost = p["qty"] * p["price"] + p["fee"]
        proceeds = p["qty"] * px - fee
        trips.append({"ticker": cols[j], "entry_date": dates[p["i"]], "exit_date": dates[i],
                      "days": i - p["i"], "qty": p["qty"], "entry": p["price"], "exit": px,
                      "pnl": proceeds - cost + p["div"], "return": (proceeds + p["div"]) / cost - 1,
                      "reason": reason})

    def price_now(i, j):
        v = OPEN[i, j]
        return v if np.isfinite(v) else C[i, j]

    for i in range(first, last):
        # 1. yesterday's exit signals sell at the open, then yesterday's entries buy
        for j, why in list(pending_out.items()):
            if j in pos and np.isfinite(price_now(i, j)):
                close_position(i, j, price_now(i, j), why)
        pending_out = {}
        if pending_in:
            held = {j: p["qty"] * (price_now(i, j) if np.isfinite(price_now(i, j)) else p["price"])
                    for j, p in pos.items()}
            equity = cash + sum(held.values())
            for j in pending_in:
                if len(pos) >= sizing.max_positions or j in pos:
                    continue
                px = price_now(i, j)
                a = ATR[i - 1, j] if i > 0 else np.nan
                if not np.isfinite(px) or px <= 0:
                    continue
                stop = px - exits.stop_atr * a if exits.stop_atr and np.isfinite(a) else None
                fillpx = costs.fill_price(px, 1)
                if stop is not None and stop < px:
                    qty = sizing.risk * equity / (fillpx - stop)
                else:
                    qty = sizing.max_weight * equity / fillpx
                qty = min(qty, sizing.max_weight * equity / fillpx)
                fee_rate = costs.commission(fillpx, max(qty, 1)) / (max(qty, 1) * fillpx)
                qty = math.floor(min(qty, cash / (fillpx * (1 + fee_rate + 1e-9))))
                if qty < 1:
                    continue
                paid_px, fee = fill(i, j, qty, px, "entry")
                target = paid_px + exits.target_atr * a if exits.target_atr and np.isfinite(a) else None
                pos[j] = {"qty": qty, "price": paid_px, "fee": fee, "i": i, "stop": stop, "target": target,
                          "high": paid_px, "div": 0.0}
            pending_in = []

        # 2. stops and targets inside the day (a gap through the level fills at the open)
        for j in list(pos):
            p = pos[j]
            o, h, lo = OPEN[i, j], H[i, j], L[i, j]
            if not np.isfinite(C[i, j]):
                continue
            o = o if np.isfinite(o) else C[i, j]
            h = h if np.isfinite(h) else max(o, C[i, j])
            lo = lo if np.isfinite(lo) else min(o, C[i, j])
            today = p["i"] == i                      # bought at this open: no gap to check
            stop, target = p["stop"], p["target"]
            if stop is not None and (lo <= stop or (not today and o <= stop)):
                close_position(i, j, o if (not today and o <= stop) else stop,
                               "trailing" if p.get("trailed") else "stop")
            elif target is not None and (h >= target or (not today and o >= target)):
                close_position(i, j, o if (not today and o >= target) else target, "target")

        # 3. dividends on the ex-date, after tax
        for j, p in pos.items():
            if DIV[i, j]:
                gross = p["qty"] * DIV[i, j]
                cash += gross * (1 - dividend_tax)
                p["div"] += gross * (1 - dividend_tax)
                paid += gross * (1 - dividend_tax)
                taxed += gross * dividend_tax

        # 4. prices stopped: sold at the last close
        for j in [j for j in pos if last_valid[j] < i]:
            close_position(i, j, C[last_valid[j], j], "delisted")

        # 5. value at the close
        invested = float(sum(p["qty"] * C[i, j] for j, p in pos.items() if np.isfinite(C[i, j])))
        value = cash + invested
        rows.append({"date": dates[i], "value": value, "cash": cash, "invested": invested,
                     "ret": value / prev_value - 1, "positions": len(pos)})
        prev_value = value
        if i + 1 >= last:
            break

        # 6. at the close: trailing stops, time limits, exit signals
        for j, p in pos.items():
            if not np.isfinite(C[i, j]):
                continue
            p["high"] = max(p["high"], C[i, j])
            if exits.trail_atr and np.isfinite(ATR[i, j]):
                trail = p["high"] - exits.trail_atr * ATR[i, j]
                if p["stop"] is None or trail > p["stop"]:
                    p["stop"], p["trailed"] = trail, True
            if exits.max_days and i - p["i"] >= exits.max_days:
                pending_out[j] = "time"
            elif exits.signal and EXIT[i, j]:
                pending_out[j] = "signal"

        # 7. at the close: new entries, best score first, into the slots free at tomorrow's open
        free = sizing.max_positions - (len(pos) - len(pending_out))
        if free > 0:
            cand = np.flatnonzero(ENTRY[i] & MEM[i] & valid[i])
            cand = [j for j in cand if j not in pos]
            if cand:
                s = SCORE[i, cand]
                order = np.argsort(-np.nan_to_num(s, nan=-np.inf), kind="stable")
                pending_in = [cand[k] for k in order[:free]]

    daily = pd.DataFrame(rows).set_index("date")
    daily.iloc[0, daily.columns.get_loc("ret")] = daily["value"].iloc[0] / capital - 1
    trades = pd.DataFrame(fills, columns=["date", "ticker", "qty", "price", "commission", "reason"])
    rt = pd.DataFrame(trips, columns=["ticker", "entry_date", "exit_date", "days", "qty", "entry", "exit",
                                      "pnl", "return", "reason"])
    return SwingResult(name or setup.name, daily, trades, {}, paid, taxed, fees, capital, rt)


def open_positions(r: SwingResult) -> pd.DataFrame:
    """Entries without an exit yet (their fills minus the closed round trips)."""
    t = r.trades
    if t.empty:
        return t
    net = t.groupby("ticker")["qty"].sum()
    return net[net > 0].rename("shares").to_frame()


def trade_stats(r: SwingResult) -> dict:
    """How the closed trades went: count, hit rate, average win and loss, profit factor, holding days."""
    rt = r.round_trips
    if rt is None or rt.empty:
        return {"trades": 0}
    wins, losses = rt[rt["pnl"] > 0], rt[rt["pnl"] <= 0]
    years = max((r.daily.index[-1] - r.daily.index[0]).days / 365.25, 1e-9)
    out = {
        "trades": len(rt), "per_year": len(rt) / years, "win_rate": len(wins) / len(rt),
        "avg_win": wins["return"].mean() if len(wins) else math.nan,
        "avg_loss": losses["return"].mean() if len(losses) else math.nan,
        "profit_factor": wins["pnl"].sum() / -losses["pnl"].sum() if losses["pnl"].sum() < 0 else math.inf,
        "avg_days": rt["days"].mean(),
        "exposure": float((r.daily["invested"] / r.daily["value"]).mean()),
    }
    for reason, n in rt["reason"].value_counts().items():
        out[f"exit_{reason}"] = n
    return out
