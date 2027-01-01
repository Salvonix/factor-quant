"""How much of the index the stored prices cover, on each date and for each membership.

Yahoo has no history for many companies that left the index (acquired, bankrupt, taken private). Those
are exactly the ones a survivorship-free test needs, so the gap is measured, not hidden:

* ``monthly``: on each month's last trading day, the members, how many have a price that day (within a
  week), and the share;
* ``intervals``: for each membership, whether prices cover all of it, part of it, or none;
* a reused ticker (Yahoo serves the current company under an old ticker) shows up as prices starting
  long after the membership did, or covering a membership that ended before them: "partial" or "none".

Tests should start where coverage is high; the report says where that is.
"""
from __future__ import annotations

import pandas as pd

from factor import prices, universe

STALE = pd.Timedelta(days=7)           # a price within a week of the date counts as covered


def _spans(root) -> dict[str, tuple[pd.Timestamp, pd.Timestamp]]:
    s = prices.spans(root)
    return {r.ticker: (r.first, r.last) for r in s.itertuples()}


def monthly(intervals: pd.DataFrame, root, start=None, end=None, spans: dict | None = None) -> pd.DataFrame:
    """Per month end: members, covered (a price within a week of that day), share, and who is missing."""
    spans = spans if spans is not None else _spans(root)
    first = pd.Timestamp(start) if start is not None else intervals["start"].min()
    last = pd.Timestamp(end) if end is not None else pd.Timestamp(universe.as_of(intervals))
    rows = []
    for d in pd.date_range(first, last, freq="BME"):
        m = universe.members(intervals, d)
        have = [t for t in m if t in spans and spans[t][0] <= d and spans[t][1] >= d - STALE]
        rows.append({"date": d.date(), "members": len(m), "covered": len(have),
                     "share": len(have) / len(m) if m else float("nan"),
                     "missing": ",".join(sorted(set(m) - set(have)))})
    return pd.DataFrame(rows)


def yearly(table: pd.DataFrame) -> pd.DataFrame:
    """The monthly table summarized per year: average and lowest share of members covered."""
    t = table.assign(year=pd.to_datetime(table["date"]).dt.year)
    return (t.groupby("year")
             .agg(members=("members", "mean"), covered=("covered", "mean"), share=("share", "mean"),
                  lowest=("share", "min"))
             .round({"members": 0, "covered": 0, "share": 3, "lowest": 3}))


def intervals(intervals_table: pd.DataFrame, root, spans: dict | None = None, today=None) -> pd.DataFrame:
    """Each membership with its status: "full", "partial" (prices start late or stop early) or "none"."""
    spans = spans if spans is not None else _spans(root)
    today = pd.Timestamp(today) if today is not None else pd.Timestamp(universe.as_of(intervals_table))
    rows = []
    for r in intervals_table.itertuples():
        end = r.end if pd.notna(r.end) else today
        span = spans.get(getattr(r, "series", r.ticker))
        if span is None or span[0] > end or span[1] < r.start:
            status, covered_from, covered_to = "none", None, None
        else:
            lo, hi = max(span[0], r.start), min(span[1], end)
            late = (lo - r.start) > STALE
            early = (end - hi) > STALE
            status = "partial" if late or early else "full"
            covered_from, covered_to = lo.date(), hi.date()
        rows.append({"ticker": r.ticker, "series": getattr(r, "series", r.ticker), "company": r.company,
                     "start": r.start.date(),
                     "end": r.end.date() if pd.notna(r.end) else None, "status": status,
                     "covered_from": covered_from, "covered_to": covered_to})
    return pd.DataFrame(rows)


def first_good_year(table: pd.DataFrame, threshold: float = 0.95) -> int | None:
    """The first year from which every month covers at least ``threshold`` of the members."""
    y = yearly(table)
    ok = y["lowest"] >= threshold
    for year in y.index:
        if ok.loc[year:].all():
            return int(year)
    return None
