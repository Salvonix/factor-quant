"""Command line.

    python -m factor universe --root data              download the S&P 500 membership history
    python -m factor prices --root data                daily prices for every past and present member
    python -m factor prices --root data --refresh      download every ticker again (after splits, new data)
    python -m factor coverage --root data              how much of the index the prices cover, per year
"""
from __future__ import annotations

import argparse
import sys
from datetime import date

import pandas as pd

from factor import coverage, prices, universe

BENCHMARKS = ["SPY"]                  # downloaded with the members: the benchmark, with its dividends


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="factor", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("universe", help="download the membership history")
    p = sub.add_parser("prices", help="download daily prices and dividends from Yahoo")
    p.add_argument("--start", default="1995-12-01", help="first date (default 1995-12-01)")
    p.add_argument("--since", default=None, help="only tickers that were members on or after this date")
    p.add_argument("--refresh", action="store_true", help="download tickers already stored again")
    p.add_argument("--retry-missing", action="store_true", help="try again tickers Yahoo had nothing for")
    p.add_argument("--tickers", nargs="*", help="only these tickers")
    c = sub.add_parser("coverage", help="share of index members with prices, per year")
    c.add_argument("--from", dest="start", default=None, help="first month (default: 1996)")
    c.add_argument("--csv", default=None, help="also write the per-membership table to this CSV")
    for s in (u, p, c):
        s.add_argument("--root", default="data", help="data folder (default: data)")
    a = ap.parse_args(argv)

    if a.cmd == "universe":
        out = universe.download(a.root)
        t = universe.load(a.root)
        print(f"{out}: {len(t)} membership intervals, {t['ticker'].nunique()} tickers, "
              f"{t['start'].min().date()} to {universe.as_of(t)}; members today: "
              f"{len(universe.members(t, universe.as_of(t)))}")
        return 0

    if a.cmd == "prices":
        t = universe.load(a.root)
        tickers = a.tickers or [*universe.ever_members(t, start=a.since), *BENCHMARKS]
        got, lost = prices.download(tickers, a.root, start=date.fromisoformat(a.start), refresh=a.refresh,
                                    retry_missing=a.retry_missing, echo=lambda x: print(x, flush=True))
        print(f"stored {len(got)}, not found on Yahoo {len(lost)} (listed in "
              f"{a.root}/prices/{prices.MISSING}); next: python -m factor coverage --root {a.root}")
        return 0

    t = universe.load(a.root)
    table = coverage.monthly(t, a.root, start=a.start)
    with pd.option_context("display.width", 120, "display.max_rows", 100):
        print(coverage.yearly(table).to_string())
    good = coverage.first_good_year(table)
    if good:
        print(f"\nEvery month covers at least 95% of the members from {good} on.")
    else:
        print("\nNo year from which every month covers 95% of the members.")
    iv = coverage.intervals(t, a.root)
    counts = iv["status"].value_counts()
    print("Memberships: " + ", ".join(f"{k} {counts.get(k, 0)}" for k in ("full", "partial", "none")))
    if a.csv:
        iv.to_csv(a.csv, index=False)
        print(f"per-membership table: {a.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
