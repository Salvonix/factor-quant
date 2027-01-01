"""Command line.

    python -m factor universe --root data              download the S&P 500 membership history
    python -m factor prices --root data                daily prices for every past and present member
    python -m factor prices --root data --refresh      download every ticker again (after splits, new data)
    python -m factor fill --root data                  what Yahoo lacks, from Tiingo (TIINGO_API_KEY; paced)
    python -m factor coverage --root data              how much of the index the prices cover, per year
    python -m factor backtest --root data --start 2010 equal-weight S&P 500 members against holding SPY
"""
from __future__ import annotations

import argparse
import sys
from datetime import date

import pandas as pd

from factor import backtest, coverage, metrics, prices, tiingo, universe
from factor import panel as panel_mod

BENCHMARKS = ["SPY", "RSP"]           # downloaded with the members: SPY, and RSP (the equal-weighted S&P 500 ETF)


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
    f = sub.add_parser("fill", help="download from Tiingo the companies Yahoo had nothing for")
    f.add_argument("--since", default="2000-01-01", help="only series that were members on or after this date")
    f.add_argument("--limit", type=int, default=None, help="at most this many requests this run")
    f.add_argument("--per-hour", type=int, default=48, help="pace (the free account allows about 50 an hour)")
    c = sub.add_parser("coverage", help="share of index members with prices, per year")
    c.add_argument("--from", dest="start", default=None, help="first month (default: 1996)")
    c.add_argument("--csv", default=None, help="also write the per-membership table to this CSV")
    b = sub.add_parser("backtest", help="run the strategies against holding SPY")
    b.add_argument("--start", default="2010-01-01")
    b.add_argument("--end", default=None)
    b.add_argument("--freq", choices=["M", "Q", "Y"], default="M", help="rebalance monthly, quarterly, yearly")
    b.add_argument("--capital", type=float, default=100_000.0)
    b.add_argument("--course", choices=["basic", "advanced"], default="basic", help="moomoo fee course")
    b.add_argument("--slippage", type=float, default=5.0, help="basis points per side (default 5)")
    b.add_argument("--taxable", action="store_true", help="dividends taxed as in a Japanese taxable account")
    for s in (u, p, f, c, b):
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
        every = universe.ever_members(t, start=a.since)
        tickers = a.tickers or [*[x for x in every if universe.priceable(x)], *BENCHMARKS]
        reused = [x for x in every if not universe.priceable(x)]
        if reused and not a.tickers:
            print(f"{len(reused)} membership(s) of companies whose ticker now belongs to another company "
                  f"are skipped (no prices on Yahoo), e.g. {', '.join(reused[:3])}")
        got, lost = prices.download(tickers, a.root, start=date.fromisoformat(a.start), refresh=a.refresh,
                                    retry_missing=a.retry_missing, echo=lambda x: print(x, flush=True))
        print(f"stored {len(got)}, not found on Yahoo {len(lost)} (listed in "
              f"{a.root}/prices/{prices.MISSING}); next: python -m factor coverage --root {a.root}")
        return 0

    if a.cmd == "backtest":
        return run_backtest(a)

    if a.cmd == "fill":
        t = universe.load(a.root)
        try:
            tiingo.token()
        except RuntimeError as exc:
            print(exc)
            return 1
        try:
            counts = tiingo.fill(t, a.root, since=a.since, limit=a.limit, per_hour=a.per_hour,
                                 echo=lambda x: print(x, flush=True))
        except KeyboardInterrupt:
            print("stopped; the next run carries on")
            return 0
        print("done: " + (", ".join(f"{v} {k}" for k, v in sorted(counts.items())) or "nothing to do")
              + f"; next: python -m factor coverage --root {a.root}")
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


def run_backtest(a) -> int:
    from intraday.backtest.costs import moomoo_advanced, moomoo_basic

    t = universe.load(a.root)
    names = universe.ever_members(t, start=a.start, end=a.end)
    extra = [x for x in ("RSP",) if prices.path(a.root, x).exists()]
    p = panel_mod.load(a.root, [n for n in names if prices.path(a.root, n).exists()] + extra)
    costs = (moomoo_advanced if a.course == "advanced" else moomoo_basic)(slippage_bps=a.slippage)
    tax = backtest.TAX_JAPAN_TAXABLE if a.taxable else backtest.TAX_US_WITHHOLDING
    common = dict(start=a.start, end=a.end, capital=a.capital, costs=costs, freq=a.freq, dividend_tax=tax)
    bench = backtest.run(p, backtest.hold("SPY"), name="hold SPY", **common)
    variants = [backtest.run(p, backtest.equal_weight(), intervals=t, name="equal weight, all members", **common)]
    if extra:                              # the real equal-weighted index: the gap to it measures the missing data
        variants.append(backtest.run(p, backtest.hold("RSP"), name="hold RSP (equal-weight ETF)", **common))
    shown = metrics.table(variants, bench)
    pct = ["total_return", "cagr", "volatility", "max_drawdown", "worst_year", "turnover_per_year",
           "alpha_per_year", "excess_cagr"]
    shown[pct] = shown[pct].astype(float).mul(100).round(2)
    with pd.option_context("display.width", 200, "display.max_columns", 30):
        print(shown.rename(columns={c: c + " %" for c in pct}).to_string())
        print("\nReturn per calendar year (%):")
        print((metrics.yearly_returns(bench, *variants) * 100).round(1).to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
