"""Daily prices and dividends, one file per ticker: ``<root>/prices/<TICKER>.parquet``.

Columns: date, open, high, low, close, adj_close, volume, dividends, splits. ``close`` is adjusted
for splits but not for dividends (Yahoo's "Close"); ``dividends`` are cash per share on the ex-date, on
the same split basis. The backtest computes total returns itself from close and dividends, so it can
take the US withholding tax off each dividend; ``adj_close`` (Yahoo's dividend-adjusted close) is kept
only to cross-check that.

Yahoo rewrites a stock's whole history when it splits, so a refresh downloads a ticker's history
again rather than appending to it. Yahoo has nothing for many companies that were delisted or
acquired, and may serve a reused ticker's current company for an earlier one: see factor.coverage.
"""
from __future__ import annotations

import time as _time
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from factor.universe import yahoo_symbol

COLUMNS = ["date", "open", "high", "low", "close", "adj_close", "volume", "dividends", "splits"]
YAHOO = {"Open": "open", "High": "high", "Low": "low", "Close": "close", "Adj Close": "adj_close",
         "Volume": "volume", "Dividends": "dividends", "Stock Splits": "splits"}
MISSING = "_missing.csv"


def path(root, ticker: str) -> Path:
    return Path(root) / "prices" / f"{ticker.upper()}.parquet"


def stored(root) -> list[str]:
    d = Path(root) / "prices"
    return sorted(p.stem for p in d.glob("*.parquet")) if d.exists() else []


def load(root, ticker: str) -> pd.DataFrame | None:
    p = path(root, ticker)
    if not p.exists():
        return None
    df = pd.read_parquet(p)
    df["date"] = pd.to_datetime(df["date"])
    return df


def tidy(raw: pd.DataFrame) -> pd.DataFrame:
    """One ticker's Yahoo frame (index: dates, Yahoo's column names) in this project's columns."""
    df = raw.rename(columns=YAHOO)
    for c in COLUMNS[1:]:
        if c not in df:
            df[c] = 0.0 if c in ("dividends", "splits") else float("nan")
    df = df.reset_index().rename(columns={df.index.name or "index": "date", "Date": "date"})
    df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None).dt.normalize()
    df = df[COLUMNS].dropna(subset=["close"])
    df = df[df["close"] > 0]
    df[["dividends", "splits"]] = df[["dividends", "splits"]].fillna(0.0)
    return df.drop_duplicates("date", keep="last").sort_values("date").reset_index(drop=True)


def yahoo_fetch(symbols: list[str], start: date) -> dict[str, pd.DataFrame]:
    """Download daily bars with dividends and splits for several Yahoo symbols at once."""
    import logging

    import yfinance as yf

    logging.getLogger("yfinance").setLevel(logging.CRITICAL)   # "possibly delisted" for every missing one
    data = yf.download(symbols, start=str(start), auto_adjust=False, actions=True, group_by="ticker",
                       progress=False, threads=True)
    out = {}
    if data is None or data.empty:
        return out
    for s in symbols:
        if isinstance(data.columns, pd.MultiIndex):
            if s not in data.columns.get_level_values(0):
                continue
            frame = data[s]
        else:                                           # a single symbol, flat columns
            frame = data
        frame = frame.dropna(how="all")
        if len(frame) and frame.get("Close") is not None and frame["Close"].notna().any():
            out[s] = frame
    return out


def _missing_file(root) -> Path:
    return Path(root) / "prices" / MISSING


def missing(root) -> pd.DataFrame:
    """Tickers Yahoo returned nothing for, with when that was tried."""
    p = _missing_file(root)
    return pd.read_csv(p) if p.exists() else pd.DataFrame(columns=["ticker", "yahoo", "tried"])


def download(tickers, root, start: date = date(1995, 12, 1), refresh: bool = False, retry_missing: bool = False,
             batch: int = 40, pause: float = 1.0, fetch=None, echo=print) -> tuple[list[str], list[str]]:
    """Download (or refresh) daily prices for ``tickers``; returns (stored, not found).

    Tickers already stored are skipped unless ``refresh``; tickers Yahoo had nothing for last time are
    skipped unless ``retry_missing``. ``fetch(symbols, start) -> {symbol: yahoo frame}`` replaces Yahoo.
    """
    fetch = fetch or yahoo_fetch
    have = set(stored(root))
    miss = missing(root)
    known_missing = set(miss["ticker"]) if not retry_missing else set()
    todo = [t.upper() for t in dict.fromkeys(tickers)
            if (refresh or t.upper() not in have) and t.upper() not in known_missing]
    echo(f"{len(todo)} ticker(s) to download ({len(have)} stored, {len(known_missing)} known missing)")
    got, lost = [], []
    for i in range(0, len(todo), batch):
        chunk = todo[i:i + batch]
        symbols = {yahoo_symbol(t): t for t in chunk}
        try:
            frames = fetch(list(symbols), start)
        except Exception as exc:  # network, rate limit: keep what worked, report the rest
            echo(f"  batch {i // batch + 1}: failed ({exc}); will retry next run")
            continue
        for sym, t in symbols.items():
            f = frames.get(sym)
            df = tidy(f) if f is not None else None
            if df is None or df.empty:
                lost.append(t)
                continue
            p = path(root, t)
            p.parent.mkdir(parents=True, exist_ok=True)
            df.to_parquet(p, index=False)
            got.append(t)
        echo(f"  {min(i + batch, len(todo))}/{len(todo)}: {len(got)} stored, {len(lost)} not found")
        if pause and i + batch < len(todo):
            _time.sleep(pause)
    if lost or retry_missing:
        keep = miss[~miss["ticker"].isin(got)] if len(miss) else miss
        new = pd.DataFrame({"ticker": lost, "yahoo": [yahoo_symbol(t) for t in lost],
                            "tried": datetime.now().strftime("%Y-%m-%d")})
        table = pd.concat([keep[~keep["ticker"].isin(lost)], new], ignore_index=True)
        table = table.sort_values("ticker").reset_index(drop=True)
        _missing_file(root).parent.mkdir(parents=True, exist_ok=True)
        table.to_csv(_missing_file(root), index=False)
    return got, lost


def spans(root) -> pd.DataFrame:
    """First and last stored date and number of days, per ticker."""
    rows = []
    for t in stored(root):
        df = pd.read_parquet(path(root, t), columns=["date"])
        d = pd.to_datetime(df["date"])
        rows.append({"ticker": t, "first": d.min(), "last": d.max(), "days": len(d)})
    return pd.DataFrame(rows, columns=["ticker", "first", "last", "days"])
