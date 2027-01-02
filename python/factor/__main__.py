"""Command line.

    python -m factor universe --root data              download the S&P 500 membership history
    python -m factor prices --root data                daily prices for every past and present member
    python -m factor prices --root data --refresh      download every ticker again (after splits, new data)
    python -m factor fill --root data                  what Yahoo lacks, from Tiingo (TIINGO_API_KEY; paced)
    python -m factor coverage --root data              how much of the index the prices cover, per year
    python -m factor backtest --root data --start 2010 equal-weight S&P 500 members against holding SPY
    python -m factor momentum --root data              12-1 momentum (top and bottom 50) against equal weight and SPY
    python -m factor momentum --root data --grid       the same for other lookbacks and basket sizes
    python -m factor dividends --root data             ten years of dividend increases against equal weight, SPY, VIG
    python -m factor report --root data                one HTML page: growth, drawdowns, years, holdings
    python -m factor swing --root data                 swing trading: buy on a signal, hold, sell on stops and signals
    python -m factor swing --root data --setup breakout --stop-atr 2 --trail-atr 3 --positions 10
"""
from __future__ import annotations

import argparse
import sys
from datetime import date

import pandas as pd

from factor import backtest, coverage, dividends, metrics, momentum, prices, report, setups, swing, tiingo, universe
from factor import panel as panel_mod

# downloaded with the members: SPY, RSP (the equal-weighted S&P 500), VIG (a dividend-growth fund)
BENCHMARKS = ["SPY", "RSP", "VIG"]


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
    m = sub.add_parser("momentum", help="12-1 momentum against equal weight and SPY")
    m.add_argument("--start", default="2010-01-01", help="first day (default 2010-01-01: 84%%+ of members priced)")
    m.add_argument("--end", default=None)
    m.add_argument("--since", default="2017-01-01",
                   help="also report from this day (default 2017-01-01: 95%%+ of members priced)")
    m.add_argument("--top", type=int, default=momentum.TOP, help=f"names held (default {momentum.TOP})")
    m.add_argument("--lookback", type=int, default=12, help="months of past return (default 12)")
    m.add_argument("--skip", type=int, default=1, help="latest months left out (default 1)")
    m.add_argument("--grid", action="store_true", help="also try lookbacks 6/9/12 months x 25/50/100 names")
    m.add_argument("--freq", choices=["M", "Q", "Y"], default="M", help="rebalance monthly, quarterly, yearly")
    m.add_argument("--capital", type=float, default=100_000.0)
    m.add_argument("--course", choices=["basic", "advanced"], default="basic", help="moomoo fee course")
    m.add_argument("--slippage", type=float, default=5.0, help="basis points per side (default 5)")
    m.add_argument("--taxable", action="store_true", help="dividends taxed as in a Japanese taxable account")
    v = sub.add_parser("dividends", help="ten years of dividend increases against equal weight, SPY and VIG")
    v.add_argument("--start", default="2010-01-01", help="first day (default 2010-01-01)")
    v.add_argument("--end", default=None)
    v.add_argument("--since", default="2017-01-01", help="also report from this day (default 2017-01-01)")
    v.add_argument("--years", type=int, default=dividends.YEARS, help="years of increases (default 10)")
    v.add_argument("--freq", choices=["M", "Q", "Y"], default="Q",
                   help="rebalance (default quarterly: the signal changes once a year)")
    v.add_argument("--capital", type=float, default=100_000.0)
    v.add_argument("--course", choices=["basic", "advanced"], default="basic",
                   help="moomoo fee course (basic suits many small orders)")
    v.add_argument("--slippage", type=float, default=5.0, help="basis points per side (default 5)")
    v.add_argument("--taxable", action="store_true", help="dividends taxed as in a Japanese taxable account")
    r = sub.add_parser("report", help="one HTML page with every strategy against SPY")
    r.add_argument("--start", default="2010-01-01")
    r.add_argument("--end", default=None)
    r.add_argument("--since", default="2017-01-01", help="second table from this day (default 2017-01-01)")
    r.add_argument("--out", default=None, help="the page (default: <root>/reports/factor-report.html)")
    r.add_argument("--capital", type=float, default=100_000.0)
    r.add_argument("--course", choices=["basic", "advanced"], default="basic", help="moomoo fee course")
    r.add_argument("--slippage", type=float, default=5.0, help="basis points per side (default 5)")
    r.add_argument("--taxable", action="store_true", help="dividends taxed as in a Japanese taxable account")
    w = sub.add_parser("swing", help="buy on a signal, hold for days or weeks, sell on stops, targets, signals")
    w.add_argument("--setup", default="all", choices=["all", *setups.SETUPS],
                   help="entry and exit signals (default: all four, each with its own default exits)")
    w.add_argument("--start", default="2010-01-01")
    w.add_argument("--end", default=None)
    w.add_argument("--since", default="2017-01-01", help="also report from this day (default 2017-01-01)")
    w.add_argument("--stop-atr", type=float, default=None, help="initial stop, ATRs under the entry (0: none)")
    w.add_argument("--trail-atr", type=float, default=None, help="trailing stop, ATRs under the high close (0: none)")
    w.add_argument("--target-atr", type=float, default=None, help="take profit, ATRs over the entry (0: none)")
    w.add_argument("--max-days", type=int, default=None, help="sell after this many trading days (0: no limit)")
    w.add_argument("--no-signal-exit", action="store_true", help="ignore the setup's exit signal")
    w.add_argument("--risk", type=float, default=0.01, help="equity lost if a stop is hit (default 0.01 = 1%%)")
    w.add_argument("--positions", type=int, default=10, help="most positions at once (default 10)")
    w.add_argument("--max-weight", type=float, default=0.20, help="largest position (default 0.20 of equity)")
    w.add_argument("--trades", default=None, help="write every closed trade to this CSV")
    w.add_argument("--capital", type=float, default=100_000.0)
    w.add_argument("--course", choices=["basic", "advanced"], default="basic", help="moomoo fee course")
    w.add_argument("--slippage", type=float, default=5.0, help="basis points per side (default 5)")
    w.add_argument("--taxable", action="store_true", help="dividends taxed as in a Japanese taxable account")
    for s in (u, p, f, c, b, m, v, r, w):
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

    if a.cmd == "momentum":
        return run_momentum(a)

    if a.cmd == "dividends":
        return run_dividends(a)

    if a.cmd == "report":
        return run_report(a)

    if a.cmd == "swing":
        return run_swing(a)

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


def _setup(a):
    """Membership, the price panel (members from ``a.start`` on, with their earlier history) and run settings."""
    from intraday.backtest.costs import moomoo_advanced, moomoo_basic

    t = universe.load(a.root)
    names = universe.ever_members(t, start=a.start, end=a.end)
    extra = [x for x in ("RSP", "VIG") if prices.path(a.root, x).exists()]
    p = panel_mod.load(a.root, [n for n in names if prices.path(a.root, n).exists()] + extra)
    costs = (moomoo_advanced if a.course == "advanced" else moomoo_basic)(slippage_bps=a.slippage)
    tax = backtest.TAX_JAPAN_TAXABLE if a.taxable else backtest.TAX_US_WITHHOLDING
    common = dict(start=a.start, end=a.end, capital=a.capital, costs=costs, freq=a.freq, dividend_tax=tax)
    return t, p, extra, common


def run_backtest(a) -> int:
    t, p, extra, common = _setup(a)
    bench = backtest.run(p, backtest.hold("SPY"), name="hold SPY", **common)
    variants = [backtest.run(p, backtest.equal_weight(), intervals=t, name="equal weight, all members", **common)]
    if "RSP" in extra:                     # the real equal-weighted index: the gap to it measures the missing data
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


MOMENTUM_COLUMNS = ["cagr", "vs_equal_weight", "volatility", "sharpe", "max_drawdown", "worst_year",
                    "avg_positions", "turnover_per_year", "commission", "beta", "alpha_per_year"]
PCT = ["cagr", "vs_equal_weight", "volatility", "max_drawdown", "worst_year", "turnover_per_year",
       "alpha_per_year"]


def _momentum_table(results, bench, ew) -> pd.DataFrame:
    """Headline numbers, with each strategy's growth against equal weight on the same members (same data gaps)."""
    shown = metrics.table(results, bench)
    ew_cagr = float(shown.loc[ew.name, "cagr"])
    shown["vs_equal_weight"] = shown["cagr"].astype(float) - ew_cagr
    shown = shown[MOMENTUM_COLUMNS].copy()
    shown[PCT] = shown[PCT].astype(float).mul(100).round(2)
    for col, digits in (("sharpe", 2), ("beta", 2), ("avg_positions", 1), ("commission", 0)):
        shown[col] = shown[col].astype(float).round(digits)
    return shown.rename(columns={c: c + " %" for c in PCT})


def _report(a, p, bench, runs) -> None:
    """The headline table from the start and from ``a.since`` (against the first run, equal weight), and years."""
    with pd.option_context("display.width", 200, "display.max_columns", 30):
        print(f"\nFrom {p.dates[p.dates >= pd.Timestamp(a.start)][0].date()}:")
        print(_momentum_table(runs, bench, runs[0]).to_string())
        if a.since and pd.Timestamp(a.since) > pd.Timestamp(a.start):
            w = [metrics.window(r, a.since) for r in runs]
            print(f"\nFrom {a.since} (the years with full data):")
            print(_momentum_table(w, metrics.window(bench, a.since), w[0]).to_string())
        print("\nReturn per calendar year (%):")
        print((metrics.yearly_returns(bench, *runs) * 100).round(1).to_string())


SWING_COLUMNS = ["cagr", "excess_cagr", "volatility", "sharpe", "max_drawdown", "worst_year", "avg_positions",
                 "turnover_per_year", "commission", "beta", "alpha_per_year"]
SWING_PCT = ["cagr", "excess_cagr", "volatility", "max_drawdown", "worst_year", "turnover_per_year",
             "alpha_per_year"]


def _swing_table(results, bench) -> pd.DataFrame:
    shown = metrics.table(results, bench)[SWING_COLUMNS].copy()
    shown[SWING_PCT] = shown[SWING_PCT].astype(float).mul(100).round(2)
    for col, digits in (("sharpe", 2), ("beta", 2), ("avg_positions", 1), ("commission", 0)):
        shown[col] = shown[col].astype(float).round(digits)
    return shown.rename(columns={c: c + " %" for c in SWING_PCT}).rename(columns={"excess_cagr %": "vs_spy %"})


def run_swing(a) -> int:
    a.freq = "M"
    t, p, extra, common = _setup(a)
    costs, tax = common["costs"], common["dividend_tax"]
    print(f"{len(p.close.columns)} tickers, {p.dates[0].date()} to {p.dates[-1].date()}; "
          "signals at the close, trades at the next open, stops inside the day", flush=True)
    mask = swing.membership(t, p.dates, p.close.columns)
    bench = backtest.run(p, backtest.hold("SPY"), name="hold SPY", **common)
    sizing = swing.Sizing(risk=a.risk, max_positions=a.positions, max_weight=a.max_weight)
    names = list(setups.SETUPS) if a.setup == "all" else [a.setup]
    runs = []
    for key in names:
        s = setups.make(key, p, mask)
        e = s.exits
        exits = swing.Exits(stop_atr=e.stop_atr if a.stop_atr is None else a.stop_atr,
                            trail_atr=e.trail_atr if a.trail_atr is None else a.trail_atr,
                            target_atr=e.target_atr if a.target_atr is None else a.target_atr,
                            max_days=e.max_days if a.max_days is None else a.max_days,
                            signal=not a.no_signal_exit)
        rules = ", ".join(x for x in (f"stop {exits.stop_atr:g} ATR" if exits.stop_atr else "",
                                      f"trail {exits.trail_atr:g} ATR" if exits.trail_atr else "",
                                      f"target {exits.target_atr:g} ATR" if exits.target_atr else "",
                                      f"max {exits.max_days} days" if exits.max_days else "",
                                      "signal exit" if exits.signal else "") if x)
        r = swing.run(p, s, mask, start=a.start, end=a.end, capital=a.capital, costs=costs, exits=exits,
                      sizing=sizing, dividend_tax=tax, name=s.name)
        runs.append(r)
        print(f"  {s.name} ({rules}): {len(r.round_trips)} trades", flush=True)
    if a.trades:
        pd.concat([r.round_trips.assign(setup=r.name) for r in runs]).to_csv(a.trades, index=False)
        print(f"  closed trades: {a.trades}")

    with pd.option_context("display.width", 220, "display.max_columns", 30):
        print(f"\nFrom {bench.daily.index[0].date()} ({a.positions} positions at most, "
              f"{a.risk:.1%} of equity at risk per trade):")
        print(_swing_table(runs, bench).to_string())
        stats = pd.DataFrame({r.name: swing.trade_stats(r) for r in runs}).T.fillna(0)
        for col in ("win_rate", "avg_win", "avg_loss", "exposure"):
            if col in stats:
                stats[col] = (stats[col].astype(float) * 100).round(1)
        stats = stats.rename(columns={"win_rate": "win_rate %", "avg_win": "avg_win %", "avg_loss": "avg_loss %",
                                      "exposure": "invested %"})
        print("\nClosed trades:")
        print(stats.astype(float).round(2).to_string())
        if a.since and pd.Timestamp(a.since) > bench.daily.index[0]:
            print(f"\nFrom {a.since} (the years with full data):")
            print(_swing_table([metrics.window(r, a.since) for r in runs], metrics.window(bench, a.since)).to_string())
        print("\nReturn per calendar year (%):")
        print((metrics.yearly_returns(bench, *runs) * 100).round(1).to_string())
    return 0


def run_report(a) -> int:
    from pathlib import Path

    a.freq = "M"
    t, p, extra, common = _setup(a)
    quarterly = {**common, "freq": "Q"}
    print(f"{len(p.close.columns)} tickers, {p.dates[0].date()} to {p.dates[-1].date()}", flush=True)
    bench = backtest.run(p, backtest.hold("SPY"), name="hold SPY", **common)
    runs = [backtest.run(p, backtest.equal_weight(), intervals=t, name="equal weight, all members", **common),
            backtest.run(p, momentum.momentum(), intervals=t, name=momentum.name() + " (monthly)", **common),
            backtest.run(p, dividends.dividend_growth(), intervals=t, name=dividends.name() + " (quarterly)",
                         **quarterly)]
    if "VIG" in extra:
        runs.append(backtest.run(p, backtest.hold("VIG"), name="hold VIG", **common))
    tax = "Japanese taxable account" if a.taxable else "US 10% withholding"
    settings = (f"S&P 500 members on each date · {a.capital:,.0f} USD · moomoo {a.course} course · "
                f"{a.slippage:g} bp slippage a side · dividends after {tax} · trades at the next open")
    notes = ["Prices cover 84% or more of the members from 2010 and 95% or more from 2017; the missing ones are "
             "mostly companies that failed or were bought, so the earlier years flatter the stock-picking baskets.",
             "Capital gains tax is not included: in a taxable account the baskets, which sell every month or "
             "quarter, would pay it along the way while holding SPY defers it."]
    page = report.build(runs, bench, since=a.since, title="factor-quant: S&P 500 factors against SPY",
                        settings=settings, notes=notes)
    out = Path(a.out) if a.out else Path(a.root) / "reports" / "factor-report.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    print(f"written: {out.resolve()}  (open it in a browser)")
    return 0


def run_momentum(a) -> int:
    t, p, extra, common = _setup(a)
    lookback, skip = a.lookback * 21, a.skip * 21
    print(f"{len(p.close.columns)} tickers, {p.dates[0].date()} to {p.dates[-1].date()}; "
          f"signal at each month's close, trades at the next open", flush=True)
    bench = backtest.run(p, backtest.hold("SPY"), name="hold SPY", **common)
    ew = backtest.run(p, backtest.equal_weight(), intervals=t, name="equal weight, all members", **common)
    runs = [ew]
    for side in ("top", "bottom"):
        runs.append(backtest.run(p, momentum.momentum(a.top, lookback, skip, side), intervals=t,
                                 name=momentum.name(a.top, lookback, skip, side), **common))
        print(f"  {runs[-1].name}: done", flush=True)
    if "RSP" in extra:
        runs.append(backtest.run(p, backtest.hold("RSP"), name="hold RSP (equal-weight ETF)", **common))
    _report(a, p, bench, runs)

    if a.grid:
        print("\nOther settings (top names only; the same period):", flush=True)
        ew_cagr = metrics.summary(ew, bench)["cagr"]
        rows = []
        for months in (6, 9, 12):
            for top in (25, 50, 100):
                r = backtest.run(p, momentum.momentum(top, months * 21, skip), intervals=t,
                                 name=momentum.name(top, months * 21, skip), **common)
                s = metrics.summary(r, bench)
                rows.append({"lookback months": months, "names": top, "cagr %": s["cagr"] * 100,
                             "vs equal weight %": (s["cagr"] - ew_cagr) * 100,
                             "sharpe": s["sharpe"], "max_drawdown %": s["max_drawdown"] * 100,
                             "turnover_per_year %": s["turnover_per_year"] * 100})
                print(f"  {r.name}: done", flush=True)
        print(pd.DataFrame(rows).round(2).to_string(index=False))
    return 0


def run_dividends(a) -> int:
    t, p, extra, common = _setup(a)
    every = dict(M="month", Q="quarter", Y="year")[a.freq]
    print(f"{len(p.close.columns)} tickers, {p.dates[0].date()} to {p.dates[-1].date()}; "
          f"signal at each {every}'s close, trades at the next open", flush=True)
    bench = backtest.run(p, backtest.hold("SPY"), name="hold SPY", **common)
    runs = [backtest.run(p, backtest.equal_weight(), intervals=t, name="equal weight, all members", **common)]
    for cut in (0.0, 0.25):
        runs.append(backtest.run(p, dividends.dividend_growth(a.years, cut), intervals=t,
                                 name=dividends.name(a.years, cut), **common))
        print(f"  {runs[-1].name}: done", flush=True)
    if "VIG" in extra:                 # the real dividend-growth fund (cap-weighted, since 2006)
        runs.append(backtest.run(p, backtest.hold("VIG"), name="hold VIG (dividend growth ETF)", **common))
    else:
        print(f"  (no VIG prices: python -m factor prices --root {a.root} --tickers VIG  adds the real fund)")
    _report(a, p, bench, runs)

    last = p.dates[-1]
    members = [x for x in universe.members(t, last) if x in p.close.columns and pd.notna(p.close.at[last, x])]
    names = dividends.growers(p, members, a.years)
    print(f"\nQualifying on {last.date()}: {len(names)} of {len(members)} members priced that day")
    print("  " + ", ".join(names[:40]) + (" ..." if len(names) > 40 else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
