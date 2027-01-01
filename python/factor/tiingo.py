"""A second price source for what Yahoo lacks: Tiingo keeps many delisted US stocks.

Yahoo deletes a stock's history once it stops trading, which leaves most companies that left the
S&P 500 without prices (see factor.coverage). Tiingo's end-of-day API keeps many of them. ``fill``
asks Tiingo only for the series Yahoo had nothing for, converts the answer to this project's format,
and stores it next to the Yahoo files; ``data/prices/_tiingo.csv`` records every attempt, so a run can
stop at any time and the next one carries on.

Tiingo's prices are raw (not adjusted for later splits); ``divCash`` is the dividend on its ex-date
and ``splitFactor`` the split on its day. ``tidy`` divides every price and dividend by the product of
the splits after it, the basis Yahoo uses, and keeps Tiingo's fully adjusted close as ``adj_close``.

A ticker can have been reused. A download is kept only if its dates fit the memberships it is meant
for: it must overlap them, and for a company whose ticker now belongs to another one (``WM@20080930``)
it must end within two months of that company's last day in the index. Anything else is recorded as
"mismatch" and left out.

The free account allows about 50 requests an hour and 1,000 a day; ``fill`` paces itself
(``per_hour``) and stops when Tiingo says the limit is reached. The API token is read from the
``TIINGO_API_KEY`` environment variable and never written anywhere.
"""
from __future__ import annotations

import json
import os
import time as _time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from factor import prices, universe

API = "https://api.tiingo.com/tiingo/daily/{ticker}/prices"
LOG = "_tiingo.csv"
SLACK = pd.Timedelta(days=60)


class RateLimited(RuntimeError):
    pass


class NotFound(RuntimeError):
    pass


def token() -> str:
    t = os.environ.get("TIINGO_API_KEY", "").strip()
    if not t:
        raise RuntimeError("no Tiingo token: set it with  setx TIINGO_API_KEY \"your-token\"  and open a new "
                           "PowerShell window")
    return t


def tiingo_symbol(series: str) -> str:
    """Tiingo's ticker for a series: the ticker before any ``@date``, share classes with a dash."""
    return universe.yahoo_symbol(series.split("@", 1)[0])


def http_fetch(symbol: str, start: str) -> list[dict]:
    """GET the daily prices of ``symbol`` from ``start``; raises NotFound or RateLimited."""
    url = API.format(ticker=urllib.parse.quote(symbol.lower())) + f"?startDate={start}&format=json"
    req = urllib.request.Request(url, headers={"Authorization": f"Token {token()}",
                                               "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310 (a fixed https URL)
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise NotFound(symbol) from exc
        if exc.code == 429:
            raise RateLimited(exc.read().decode("utf-8", "replace")[:200]) from exc
        raise
    if isinstance(data, dict):                       # {"detail": "..."}: not found, or the limit
        detail = str(data.get("detail", data))
        if "limit" in detail.lower():
            raise RateLimited(detail)
        raise NotFound(detail)
    return data


def tidy(rows: list[dict]) -> pd.DataFrame:
    """Tiingo's answer in this project's columns, prices and dividends on the split basis of today."""
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=prices.COLUMNS)
    df["date"] = pd.to_datetime(df["date"], utc=True).dt.tz_localize(None).dt.normalize()
    df = df.sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
    split = df.get("splitFactor", pd.Series(1.0, index=df.index)).fillna(1.0).replace(0, 1.0).astype(float)
    later = split[::-1].cumprod()[::-1].shift(-1).fillna(1.0)      # product of the splits after each day
    out = pd.DataFrame({"date": df["date"]})
    for c in ("open", "high", "low", "close"):
        out[c] = df[c].astype(float) / later
    out["adj_close"] = df["adjClose"].astype(float) if "adjClose" in df else out["close"]
    out["volume"] = df["volume"].astype(float) * later if "volume" in df else np.nan
    out["dividends"] = df["divCash"].fillna(0.0).astype(float) / later if "divCash" in df else 0.0
    out["splits"] = split.where(split != 1.0, 0.0)
    out = out.dropna(subset=["close"])
    return out[out["close"] > 0][prices.COLUMNS].reset_index(drop=True)


def windows(intervals: pd.DataFrame) -> pd.DataFrame:
    """Per series: the first day it was a member and the last (today for current members)."""
    today = pd.Timestamp(universe.as_of(intervals))
    t = intervals.assign(last=intervals["end"].fillna(today + pd.Timedelta(days=1)) - pd.Timedelta(days=1))
    return t.groupby("series").agg(first=("start", "min"), last=("last", "max"))


def fits(df: pd.DataFrame, series: str, window) -> tuple[bool, str]:
    """Whether downloaded prices can belong to the series' memberships (see the module docstring)."""
    if df.empty:
        return False, "empty"
    first, last = df["date"].min(), df["date"].max()
    if last < window["first"] or first > window["last"]:
        return False, f"mismatch: prices {first.date()}..{last.date()}, member {window['first'].date()}.." \
                      f"{window['last'].date()}"
    if not universe.priceable(series) and last > window["last"] + SLACK:
        return False, f"mismatch: prices run to {last.date()}, long after {window['last'].date()} (another company)"
    return True, "ok"


def _log_path(root) -> Path:
    return Path(root) / "prices" / LOG


def log(root) -> pd.DataFrame:
    p = _log_path(root)
    return pd.read_csv(p) if p.exists() else pd.DataFrame(columns=["series", "symbol", "status", "tried"])


def todo(intervals: pd.DataFrame, root, since=None) -> list[str]:
    """Series with memberships (from ``since``) and no stored prices, not yet tried on Tiingo."""
    have = set(prices.stored(root))
    tried = set(log(root)["series"])
    names = universe.ever_members(intervals, start=since)
    return [s for s in names if s not in have and s not in tried]


def fill(intervals: pd.DataFrame, root, since=None, limit: int | None = None, per_hour: int = 48,
         start: str = "1995-12-01", fetch=None, sleep=_time.sleep, echo=print) -> dict:
    """Download from Tiingo the series Yahoo had nothing for; returns counts per status."""
    fetch = fetch or http_fetch
    names = todo(intervals, root, since)
    if limit is not None:
        names = names[:limit]
    win = windows(intervals)
    echo(f"{len(names)} series to try on Tiingo (about {len(names) / max(per_hour, 1):.1f} hours at "
         f"{per_hour} an hour); stop with Ctrl+C at any time, the next run carries on")
    counts: dict[str, int] = {}
    rows = log(root).to_dict("records")
    try:
        for k, s in enumerate(names):
            sym = tiingo_symbol(s)
            try:
                df = tidy(fetch(sym, start))
                ok, why = fits(df, s, win.loc[s])
                if ok:
                    p = prices.path(root, s)
                    p.parent.mkdir(parents=True, exist_ok=True)
                    df.to_parquet(p, index=False)
                    status = "stored"
                else:
                    status = why
            except NotFound:
                status = "not found"
            except RateLimited as exc:
                echo(f"Tiingo's limit reached ({exc}); run again later (the hourly limit resets each hour, "
                     "the daily one at midnight New York time)")
                break
            rows.append({"series": s, "symbol": sym, "status": status, "tried": datetime.now().strftime("%Y-%m-%d")})
            key = status.split(":", 1)[0]
            counts[key] = counts.get(key, 0) + 1
            if (k + 1) % 10 == 0 or k + 1 == len(names):
                echo(f"  {k + 1}/{len(names)}: " + ", ".join(f"{v} {n}" for n, v in sorted(counts.items())))
                _save(root, rows)
            if k + 1 < len(names) and per_hour:
                sleep(3600 / per_hour)
    finally:
        _save(root, rows)
    return counts


def _save(root, rows) -> None:
    p = _log_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=["series", "symbol", "status", "tried"]).drop_duplicates(
        "series", keep="last").to_csv(p, index=False)
