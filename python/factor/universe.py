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

**Renames.** When a company's ticker changes (Facebook's FB became META on 2022-06-09), the list
ends one membership and starts another on the same day. Yahoo files the whole history under the
current ticker only, so each membership also gets a ``series``: the ticker at the end of its chain of
renames, taken from the same source's change log (reason "rename"). Prices are stored and looked up
by series, so FB's years in the index use META's prices. Strategies see series names.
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
CHANGES_URL = f"https://raw.githubusercontent.com/fja05680/sp500/{SOURCE_COMMIT}/inputs/sp500_changes.csv"
FILE = "sp500_intervals.csv"
CHANGES = "sp500_changes.csv"


def path(root) -> Path:
    return Path(root) / "universe" / FILE


def download(root, url: str = SOURCE_URL, changes_url: str = CHANGES_URL, fetch=None) -> Path:
    """Download the membership intervals and the change log into ``<root>/universe/``; return the intervals' path.

    ``fetch(url) -> bytes`` replaces the network (tests).
    """
    get = fetch or _get
    data, changes = get(url), get(changes_url)
    parse(data, changes)                                   # refuse a broken file before writing anything
    out = path(root)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    (out.parent / CHANGES).write_bytes(changes)
    (out.parent / "SOURCE.txt").write_text(
        f"S&P 500 membership intervals and change log from fja05680/sp500 (MIT licence)\n{url}\n{changes_url}\n",
        encoding="utf-8")
    return out


def _get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as r:  # noqa: S310 (a fixed https URL)
        return r.read()


def _text(data: bytes | str) -> str:
    return data.decode("utf-8") if isinstance(data, bytes) else data


def renames(changes: bytes | str) -> pd.DataFrame:
    """The ticker changes in the change log: date, old, new."""
    c = pd.read_csv(io.StringIO(_text(changes)))
    r = c[(c["reason"] == "rename") & (c["action"] == "remove") & c["related"].notna()]
    return pd.DataFrame({"date": pd.to_datetime(r["date"]), "old": r["ticker"].str.upper(),
                         "new": r["related"].astype(str).str.upper()}).reset_index(drop=True)


def parse(data: bytes | str, changes: bytes | str | None = None) -> pd.DataFrame:
    """The intervals as a table: ticker, company, start, end (end is NaT while a member), series.

    ``series`` is the ticker at the end of the membership's chain of renames (the ticker itself when
    there is none, or without ``changes``).
    """
    t = pd.read_csv(io.StringIO(_text(data)))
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
    t = t[["ticker", "company", "start", "end"]].sort_values(["start", "ticker"]).reset_index(drop=True)
    t["series"] = t["ticker"]
    final = {i: i for i in t.index}                        # each membership -> the last one of its rename chain
    if changes is not None:
        t = _split_takeovers(t, renames(changes))
        t["series"] = t["ticker"]
        final = {i: i for i in t.index}
        nxt = {}                                           # interval index -> the interval its rename starts
        for r in renames(changes).itertuples():
            a = t.index[(t["ticker"] == r.old) & (t["end"] == r.date)]
            b = t.index[(t["ticker"] == r.new) & (t["start"] == r.date)]
            if len(a) == 1 and len(b) == 1:
                nxt[a[0]] = b[0]
            elif len(a) == 1:                              # same company, another share class (CMCSK -> CMCSA)
                span = t.index[(t["ticker"] == r.new) & (t["start"] < r.date)
                               & (t["end"].isna() | (t["end"] > r.date))]
                if len(span) == 1:
                    nxt[a[0]] = span[0]
        for i in t.index:
            j, seen = i, set()
            while j in nxt and j not in seen:
                seen.add(j)
                j = nxt[j]
            final[i] = j
            t.at[i, "series"] = t.at[j, "ticker"]
        # an earlier membership of the same company under the same ticker, with no rename of its own
        # (ACE Limited left in 2008 and came back in 2010 before becoming CB) follows the later one
        for i in t.index:
            if final[i] != i:
                continue
            same = [k for k in t.index if k != i and final[k] != k and t.at[k, "ticker"] == t.at[i, "ticker"]
                    and t.at[k, "company"] == t.at[i, "company"]]
            if same:
                final[i] = final[same[0]]
                t.at[i, "series"] = t.at[final[i], "ticker"]
    return _split_reused(t, final)


def _same_company(a: str, b: str) -> bool:
    """Loose match of two names of one company: the first word, ignoring case and any parenthesis
    ("Comcast (Class A Special)" and "Comcast"; not "NationsBank" and "Bank of America")."""
    def first(x: str) -> str:
        x = str(x).split("(", 1)[0].strip().lower()
        return x.split()[0] if x else ""
    return first(a) == first(b)


def _split_takeovers(t: pd.DataFrame, rn: pd.DataFrame) -> pd.DataFrame:
    """Split a membership where an acquirer took over the target's ticker while the target was a member.

    NationsBank bought BankAmerica in 1998 and took its ticker, BAC; the list shows one BAC membership
    from 1996, named after today's company. Yahoo's BAC history is NationsBank's. So the BAC membership
    is cut on the day NB became BAC: before it, the target (no prices under that ticker any more: it
    gets a series of its own); from it, the acquirer, linked to NB by the rename. A second share class
    folded into the first (Comcast's CMCSK into CMCSA) is the same company and is not cut.
    """
    t = t.copy()
    for r in rn.sort_values("date").itertuples():
        a = t[(t["ticker"] == r.old) & (t["end"] == r.date)]
        if len(a) != 1 or ((t["ticker"] == r.new) & (t["start"] == r.date)).any():
            continue
        span = t[(t["ticker"] == r.new) & (t["start"] < r.date) & (t["end"].isna() | (t["end"] > r.date))]
        if len(span) != 1 or _same_company(span.iloc[0]["company"], a.iloc[0]["company"]):
            continue
        i = span.index[0]
        after = t.loc[i].copy()
        after["start"] = r.date
        t.at[i, "end"] = r.date
        t.at[i, "company"] = f"{t.at[i, 'company']} (ticker's holder before {r.date.date()})"
        t = pd.concat([t, after.to_frame().T], ignore_index=True)       # at once: a later rename may need it
    t["start"] = pd.to_datetime(t["start"])
    t["end"] = pd.to_datetime(t["end"])
    return t.sort_values(["start", "ticker"]).reset_index(drop=True)


def _split_reused(t: pd.DataFrame, final: dict) -> pd.DataFrame:
    """Give a reused ticker's earlier company a series of its own.

    Yahoo serves a ticker's current company only. When two different companies end up with the same
    series (Washington Mutual traded as WM until 2008; Waste Management has been WM since 2009), the
    company holding the ticker last keeps it and the other becomes ``WM@20080930`` (the series and the
    last day of that company's chain in the index): a series with no prices, reported as missing
    instead of priced with another company's history. Companies are compared by the name at the end
    of each rename chain, so Facebook (renamed Meta) and the same company leaving and coming back keep
    one series.
    """
    t = t.copy()
    company = {i: t.at[final[i], "company"] for i in t.index}
    chain_end = {i: t.at[final[i], "end"] for i in t.index}
    for name, rows in t.groupby("series"):
        latest = max(rows.index, key=lambda i: (pd.isna(chain_end[i]), chain_end[i] if pd.notna(chain_end[i])
                                                else pd.Timestamp.max))
        owner = company[latest]
        for i in rows.index:
            if company[i] != owner:
                t.at[i, "series"] = f"{name}@{chain_end[i]:%Y%m%d}"
    return t


def priceable(series: str) -> bool:
    """False for a reused ticker's earlier company (``WM@20080930``): Yahoo has no prices for it."""
    return "@" not in series


def load(root) -> pd.DataFrame:
    p = path(root)
    if not p.exists():
        raise FileNotFoundError(f"{p} not found: run  python -m factor universe --root {root}")
    ch = p.parent / CHANGES
    if not ch.exists():
        raise FileNotFoundError(f"{ch} not found: run  python -m factor universe --root {root}  again")
    return parse(p.read_bytes(), ch.read_bytes())


def _names(intervals: pd.DataFrame) -> str:
    return "series" if "series" in intervals else "ticker"


def members(intervals: pd.DataFrame, on) -> list[str]:
    """The members on day ``on`` (from ``start`` up to the day before ``end``), by series (see Renames)."""
    d = pd.Timestamp(on)
    m = (intervals["start"] <= d) & (intervals["end"].isna() | (intervals["end"] > d))
    return sorted(set(intervals.loc[m, _names(intervals)]))


def ever_members(intervals: pd.DataFrame, start=None, end=None) -> list[str]:
    """Every series that was a member at some point between ``start`` and ``end`` (inclusive)."""
    s = pd.Timestamp(start) if start is not None else pd.Timestamp.min
    e = pd.Timestamp(end) if end is not None else pd.Timestamp.max
    m = (intervals["start"] <= e) & (intervals["end"].isna() | (intervals["end"] > s))
    return sorted(set(intervals.loc[m, _names(intervals)]))


def yahoo_symbol(ticker: str) -> str:
    """Yahoo's spelling of a ticker: share classes take a dash (BRK.B -> BRK-B)."""
    return ticker.upper().replace(".", "-")


def as_of(intervals: pd.DataFrame) -> date:
    """The last date the list knows about (its latest start or end)."""
    return max(intervals["start"].max(), intervals["end"].max()).date()
