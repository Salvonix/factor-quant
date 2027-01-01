"""Who was in the S&P 500 on each day since 1996.

A backtest that picks stocks from today's index members tests only the survivors: the companies that
were dropped, acquired or went bankrupt are missing, and every strategy looks better than it was. So
the universe here is the index as it was on each date.

The membership comes from fja05680/sp500 (MIT licence, https://github.com/fja05680/sp500), pinned to
one commit so results do not move when the list is updated: one row per membership interval, with the
ticker that traded at the time, the company, the first day as a member (``start``) and the first day no
longer a member (``end``, empty for today's members). A company that left and came back has two rows;
a ticker reused by a later company (AAL: Alexander & Alexander, then American Airlines) has one row
per company.
"""
from __future__ import annotations

import io
import urllib.request
from datetime import date
from pathlib import Path

import pandas as pd

SOURCE_COMMIT = "6dbde3d1160add8a45ce407d226929854229f8c9"      # fja05680/sp500, 2026-12-23
SOURCE_URL = ("https://raw.githubusercontent.com/fja05680/sp500/"
              f"{SOURCE_COMMIT}/S%26P%20500%20Ticker%20Intervals.csv")
FILE = "sp500_intervals.csv"


def path(root) -> Path:
    return Path(root) / "universe" / FILE


def download(root, url: str = SOURCE_URL, fetch=None) -> Path:
    """Download the membership intervals into ``<root>/universe/`` and return the file's path.

    ``fetch(url) -> bytes`` replaces the network (tests).
    """
    data = (fetch or _get)(url)
    table = parse(data)
    out = path(root)
    out.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(out, index=False)
    (out.parent / "SOURCE.txt").write_text(
        f"S&P 500 membership intervals from fja05680/sp500 (MIT licence)\n{url}\n", encoding="utf-8")
    return out


def _get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as r:  # noqa: S310 (a fixed https URL)
        return r.read()


def parse(data: bytes | str) -> pd.DataFrame:
    """The intervals file as a table: ticker, company, start, end (dates; end is NaT while a member)."""
    text = data.decode("utf-8") if isinstance(data, bytes) else data
    t = pd.read_csv(io.StringIO(text))
    t = t.rename(columns={"start_date": "start", "end_date": "end"})
    missing = {"ticker", "company", "start", "end"} - set(t.columns)
    if missing:
        raise ValueError(f"unexpected membership file: no {sorted(missing)} column")
    t["ticker"] = t["ticker"].astype(str).str.strip().str.upper()
    t["start"] = pd.to_datetime(t["start"])
    t["end"] = pd.to_datetime(t["end"])
    bad = t[t["end"].notna() & (t["end"] <= t["start"])]
    if len(bad):
        raise ValueError(f"{len(bad)} intervals end before they start, e.g. {bad.iloc[0].to_dict()}")
    return t[["ticker", "company", "start", "end"]].sort_values(["start", "ticker"]).reset_index(drop=True)


def load(root) -> pd.DataFrame:
    p = path(root)
    if not p.exists():
        raise FileNotFoundError(f"{p} not found: run  python -m factor universe --root {root}")
    return parse(p.read_bytes())


def members(intervals: pd.DataFrame, on) -> list[str]:
    """The tickers in the index on day ``on`` (a member from ``start`` up to the day before ``end``)."""
    d = pd.Timestamp(on)
    m = (intervals["start"] <= d) & (intervals["end"].isna() | (intervals["end"] > d))
    return sorted(set(intervals.loc[m, "ticker"]))


def ever_members(intervals: pd.DataFrame, start=None, end=None) -> list[str]:
    """Every ticker that was a member at some point between ``start`` and ``end`` (inclusive)."""
    s = pd.Timestamp(start) if start is not None else pd.Timestamp.min
    e = pd.Timestamp(end) if end is not None else pd.Timestamp.max
    m = (intervals["start"] <= e) & (intervals["end"].isna() | (intervals["end"] > s))
    return sorted(set(intervals.loc[m, "ticker"]))


def yahoo_symbol(ticker: str) -> str:
    """Yahoo's spelling of a ticker: share classes take a dash (BRK.B -> BRK-B)."""
    return ticker.upper().replace(".", "-")


def as_of(intervals: pd.DataFrame) -> date:
    """The last date the list knows about (its latest start or end)."""
    return max(intervals["start"].max(), intervals["end"].max()).date()
