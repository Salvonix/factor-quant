# factor-quant

[![CI](https://github.com/Salvonix/factor-quant/actions/workflows/ci.yml/badge.svg)](https://github.com/Salvonix/factor-quant/actions/workflows/ci.yml)

factor-quant asks one question: do simple, well-known rules for choosing stocks beat buying the S&P 500, after the costs and taxes a real account pays?

The rules are **factors**: traits of a stock that, across many stocks, tend to explain why some do better than others. The first two tested are **momentum** (buy what rose most over the past year, skipping the last month) and **dividend growth** (companies that raised their dividend every year for ten years, which is mostly a quality filter). Each is a portfolio of S&P 500 stocks, rebalanced on a schedule and held for weeks or months, tested against holding SPY.

It follows [intraday-quant](https://github.com/Salvonix/intraday-quant), which found that no intraday strategy beats its costs on a retail account: every edge it found was smaller than the ~0.3% a round trip costs. Holding for months instead of minutes changes the arithmetic: the same cost against moves of several percent. Companion projects: [optlib-quant](https://github.com/Salvonix/optlib-quant) (option pricing) and [mmsim-quant](https://github.com/Salvonix/mmsim-quant) (a market-making simulator).

> Status: all five steps built. **Result: neither factor beats holding SPY.** Momentum picks better stocks than average, but costs and extra risk eat the edge; dividend growth gives a smoother ride (lower volatility, smaller losses in bad years) at about the index's return. See Results.

## Plan

| Step | Status | What |
|---|---|---|
| 1. Data | Done | S&P 500 members on each day since 1996; daily prices and dividends from Yahoo, delisted companies from Tiingo; coverage report; RSP as a check on what is still missing |
| 2. Engine | Done | Monthly (or quarterly, yearly) rebalancing; moomoo fees and slippage (from intraday-quant); total returns with the US dividend tax taken off; SPY as the benchmark, with its dividends |
| 3. Momentum | Done | 12-month return skipping the last month; top 50 equal weight, bottom 50 as a check; compared with equal weight on the same members; other lookbacks and sizes with `--grid` |
| 4. Dividend growth | Done | Ten years of increases, known at each date; all growers and without the highest-yielding quarter; compared with equal weight, SPY and VIG |
| 5. Report | Done | Growth and drawdown charts against SPY, headline tables, years, latest holdings and changes, as one HTML page |
| 6. Swing trading | Engine | Each stock bought on its own signal and held for days or weeks until a stop, target, trailing stop, time limit or exit signal; four setups; next: walk-forward choice of the thresholds, then a daily runner |

## Survivorship bias, and why the universe changes over time

Testing a stock-picking rule on today's S&P 500 members quietly removes every company that was dropped, acquired or went bankrupt along the way. The test then picks only from survivors, and any rule looks better than it was. So the universe here is the index **as it was on each date**: on 2000-06-30 that includes Enron and the old General Motors, not Tesla.

The membership comes from [fja05680/sp500](https://github.com/fja05680/sp500) (MIT licence), pinned to one commit: one row per membership, with the ticker that traded at the time, the first day as a member and the first day no longer a member. 1,421 memberships of 1,340 tickers from 1996-01-02 to December 2026.

Two corrections make it usable with Yahoo's prices, which are filed under each company's **current** ticker:

- **Renames.** Facebook traded as FB until 2022-06-09 and as META since. The source's change log marks 176 such ticker changes; following them, each membership gets a **series**, the ticker at the end of its chain of renames, and prices are looked up by series (FB's years use META's history). 156 memberships are renamed this way.
- **Reused tickers.** Washington Mutual traded as WM until its bankruptcy in 2008; Waste Management has been WM since 2009. Yahoo's WM is Waste Management only. When two different companies end up with the same series, the one holding the ticker last keeps it and the other gets a series of its own, `WM@20080930`, which has no prices and is counted as missing rather than priced with another company's history. 44 memberships are split off this way.

- **Takeovers of a ticker.** When an acquirer took over the target's ticker while both were in the index (NationsBank became BAC in 1998, ACE became CB in 2016, Chase Manhattan became JPM in 2001), the list shows one membership of that ticker from 1996, named after today's company. Yahoo's history under the ticker is the acquirer's. Such a membership is cut on the day of the rename: before it, the target (a series of its own, with no prices); from it, the acquirer, linked to its old ticker. Twelve such renames, among them the big bank mergers of 1998-2001; a second share class folded into the first (Comcast's CMCSK into CMCSA) is the same company and is left whole.

That leaves 1,228 series, 1,182 of which can have prices on Yahoo or Tiingo.

## Data

```
python -m factor universe --root data      # the membership history
python -m factor prices --root data        # daily prices and dividends from Yahoo (all past and present members, and SPY)
python -m factor coverage --root data      # what share of the members on each date have prices
```

Prices are stored one file per ticker, `data/prices/<TICKER>.parquet`: open, high, low, close (adjusted for splits, not for dividends), Yahoo's dividend-adjusted close for cross-checks, volume, dividends per share on the ex-date and splits. The backtest will compute total returns from the close and the dividends itself, so it can take the US withholding tax off each dividend. `--refresh` downloads everything again (Yahoo rewrites a stock's history when it splits); `--since 2010-01-01` limits the download to tickers that were members from that date on.

**The gap.** Yahoo has no history for many companies that left the index (acquired, bankrupt, taken private). Its download log says "possibly delisted" for each of them; that is expected, not an error. The coverage report measures it: per year, the average and lowest share of the members with a price, the first year from which every month covers at least 95%, and (`--csv`) every membership marked full, partial or none. Tests start where coverage is high, and the results say what was missing. Fully survivorship-free prices need a paid source such as Norgate Data.

With Yahoo alone, the first run covered 68% of the members in 2010, 77% in 2015 and 90% in 2020; 95% only from 2024. The missing are mostly companies that were acquired, went bankrupt or were taken private, the ones whose absence flatters a backtest most.

**Filling the gap from Tiingo.** Tiingo's end-of-day API keeps many delisted US stocks. With a free account (about 50 requests an hour, 1,000 a day) and its token in the `TIINGO_API_KEY` environment variable:

```
python -m factor fill --root data                 # every series Yahoo lacks that was a member from 2000 on, paced
python -m factor fill --root data --limit 40      # a short run
```

It asks only for series with no prices, converts Tiingo's raw prices to today's split basis (as Yahoo's), and keeps a download only if its dates fit the memberships it is for (a reused ticker's new company is refused). Every attempt is recorded in `data/prices/_tiingo.csv`, so a run can stop at any time and the next one carries on. The token is read from the environment, never stored.

**Measuring what is still missing.** RSP, the Invesco equal-weighted S&P 500 ETF, holds every member at the same weight since 2003, survivors or not. `python -m factor backtest` runs it next to "equal weight of all members" from our data: the gap between the two is the bias the missing companies still leave (plus RSP's fees, 0.2% a year).

## Engine

`factor.backtest.run(panel, strategy, intervals, ...)` replays a strategy day by day:

- **On each rebalance date** (the last trading day of each month, quarter or year: `freq="M" | "Q" | "Y"`) the strategy gets the index members of that day that have a price, and the prices up to that day's close, and returns target weights.
- **The trades happen at the next day's open**, never on the prices that produced the signal. Sells first, then buys with the cash they freed; whole shares (`fractional=True` to allow fractions); changes smaller than 50 USD are skipped.
- **Costs** are intraday-quant's moomoo fee models (basic or advanced course) plus slippage on every fill, 5 bp a side by default for trades at the open.
- **Dividends** are paid into cash on the ex-date, minus the US 10% withholding (`dividend_tax`; `TAX_JAPAN_TAXABLE` adds Japan's 20.315% on the rest). Capital gains tax is not modelled: it depends on when you sell, and on NISA.
- **A stock whose prices stop** (acquired, delisted) is sold at its last close.
- **The benchmark** is the same engine holding SPY, with its dividends and the same tax and costs.

`factor.metrics` reports growth per year (CAGR), volatility, Sharpe ratio, maximum drawdown, worst calendar year, turnover, commission, dividends and tax, and against SPY: beta, alpha per year and the difference in CAGR.

```
python -m factor backtest --root data --start 2010-01-01               # equal weight of all members vs SPY
python -m factor backtest --root data --start 2010-01-01 --freq Q --course advanced --taxable
```

Equal weight of every member is the first check of the engine on real data: it is a known quantity (it has beaten the cap-weighted index over long periods, mostly through smaller companies, and lagged it when the largest ones led).

## How far the data can be trusted

With Yahoo and Tiingo together, the prices cover 64% of the members in 2005, 84% in 2010, 91% in 2015 and at least 95% in every month from 2018. The missing ones are mostly companies that went bankrupt or were bought, so a basket that includes only the survivors looks better than it was.

The engine's equal weight of all members measures the gap against RSP, the real equal-weighted S&P 500 ETF. Over 2005-2010 it beat RSP by about 3% a year, over 2011-2016 by about 0.6%, and from 2017 it lands within a fraction of a percent of it: with full data the engine reproduces the real fund. So:

- results are reported **from 2010**, and again **from 2017**, the years with full data;
- each strategy is compared with **equal weight on the same members**, not only with SPY: both miss the same companies, so much of the bias cancels in the difference.

## Momentum

`factor.momentum` scores each member at a rebalance date's close by its total return (dividends reinvested) from 12 months to 1 month ago, and holds the top 50 with equal weights until the next month. The last month is left out because over a few weeks stocks tend to reverse. A stock needs a full year of prices to get a score. The bottom 50 are run too, as a check: if the signal carries information, the top should beat the bottom.

The parameters are the textbook ones (Jegadeesh and Titman, 1993), fixed before looking at these data, so nothing is fitted and no walk-forward is needed. `--grid` shows how much the result moves with other choices (lookback 6, 9 or 12 months; 25, 50 or 100 names).

```
python -m factor momentum --root data                        # from 2010, and from 2017
python -m factor momentum --root data --grid                 # plus lookbacks 6/9/12 months x 25/50/100 names
python -m factor momentum --root data --freq Q --taxable     # quarterly, dividends taxed as in a Japanese taxable account
```

Momentum is where missing data hurts most: its losers are the stocks most likely to vanish, which flatters the bottom basket less than it flatters a buy-everything basket, but can still move the numbers. Read the 2017 table as the check.

## Dividend growth

`factor.dividends` sums each member's dividends per calendar year by ex-date and keeps the members whose yearly dividend rose in each of the last ten **complete** years (eleven years of dividends, all above zero, with prices from the start: a company that listed later has no record, not a record of zeros). Only dividends already paid at the rebalance date count, and they are on today's split basis, so a split is not a cut.

Two baskets, both equally weighted and rebalanced quarterly (the signal changes once a year):

- **all growers**;
- **without the highest-yielding quarter** of them, like Vanguard's VIG: a very high yield often means the market expects a cut.

Summing by calendar year is strict: a payment that slips from December into January makes one year look short and the next long, and a special dividend looks like a cut the year after. Both drop a company for a while; neither adds one. The real VIG fund is run alongside as a check (it is cap-weighted, so it will not match exactly).

```
python -m factor prices --root data --tickers VIG            # once: the real fund, for the comparison
python -m factor dividends --root data                       # from 2010, and from 2017; today's qualifying members
python -m factor dividends --root data --taxable             # dividends taxed as in a Japanese taxable account
```

The basic fee course is the default: it charges by value, which suits many small orders (the advanced course's per-order minimum made equal weight of 500 stocks cost six times as much).

## Results

### Momentum (12-1, top 50, monthly)

S&P 500 members, 100,000 USD, moomoo basic course, 5 bp slippage a side, US dividend tax. CAGR in % a year:

| | From 2010 | From 2017 |
|---|---|---|
| Hold SPY | **13.3** | **14.0** |
| Equal weight, all members | 11.9 | 10.9 |
| Momentum, top 50 | 12.5 | 12.9 |
| Momentum, bottom 50 | 9.7 | 8.4 |
| Momentum, top 50, advanced course | 12.7 | 13.5 |
| Momentum, top 50, quarterly | 12.0 | 13.2 |

- **The signal is real.** The top 50 beat the bottom 50 by 3-5% a year and beat equal weight on the same members by 0.5% (from 2010) to 2% (from 2017). The gap is larger in the years with full data, so it is not an artefact of the missing companies.
- **It does not beat SPY.** Turnover is about 720% a year; at roughly 0.18% a trade that costs about 1.3% a year, more than the edge. Before costs it would be about level with SPY, with more risk: volatility 22% against 17%, Sharpe 0.64 against 0.82, beta 1.1. And from 2017 the largest companies led (SPY beat equal weight by 3% a year), which a basket of equally weighted picks starts behind.
- **Cheaper trading helps a little, not enough.** The advanced course adds 0.2-0.5% a year; rebalancing quarterly halves turnover but the signal goes stale, and the two roughly cancel.
- **The textbook crashes are there.** When beaten-down stocks rebound, momentum holds the wrong ones: 2016 (after the 2015 oil crash) top 50 +2.4% against bottom 50 +41.8%; 2021 (after COVID) +16.9% against +41.1%. In a slow bear market it protects: 2022 -0.5% against SPY's -18.3%.
- **No setting stands out.** Lookbacks of 6, 9 and 12 months with 25, 50 or 100 names give 10.9-14.0% a year; one of the nine beats SPY, which, picked after the fact, would be data mining. Larger baskets have smaller drawdowns and less turnover.

The same lesson as intraday-quant, at a longer horizon: the edge exists but is smaller than what it costs to trade it, among large US companies where momentum is known to be weaker than in small ones.

### Dividend growth (ten years of increases, quarterly)

Same settings. CAGR in % a year:

| | From 2010 | From 2017 | From 2010, Japanese taxable account |
|---|---|---|---|
| Hold SPY | **13.3** | **14.0** | **12.9** |
| Hold VIG (the real fund) | 12.0 | 12.8 | 11.6 |
| Dividend growth, all (about 110-140 names) | 12.6 | 11.3 | 12.1 |
| Dividend growth, top 25% yield out | 12.4 | 11.2 | 11.9 |
| Equal weight, all members | 12.0 | 11.1 | 11.6 |

- **The rule picks the right companies**: 169 members qualify at the end of 2026, long-time raisers such as ABT, ADP, AFL, CL, CLX and CVX among them.
- **Lower risk is what it buys.** From 2010 it has the best risk-adjusted numbers of everything tested: Sharpe 0.85 against SPY's 0.82, volatility 15.4% against 17.1%, beta 0.82, worst year -6.7%. It held up in bad years (2022: -6.7% against -18.3%; 2018: -2.2% against -4.7%) and lagged when the largest companies led (2023: +8.4% against +26.0%).
- **It does not beat the index on return.** From 2017, with full data, it is level with equal weight (+0.2% a year); VIG beats it by weighting by size (more Apple, Microsoft, Broadcom), not by choosing better.
- **Leaving out the highest yields adds nothing** and raises turnover from 50% to 74% a year.
- **Tax widens the gap.** In a Japanese taxable account (about 28% on US dividends) it loses 0.55% a year against SPY's 0.37%: it pays more dividends. Capital gains tax, not modelled, would add to that, since the basket sells every quarter while SPY defers it. In NISA neither applies.

### What this adds up to

Among large US companies, both textbook factors are real but small: the momentum winners beat the losers, and the dividend raisers lose less in bad years. After a retail account's costs and taxes, neither beats buying SPY. Of the two, dividend growth is the one worth holding, for a smoother ride rather than a higher return.

## Report

```
python -m factor report --root data                          # data/reports/factor-report.html
python -m factor report --root data --taxable --start 2017-01-01
```

One self-contained HTML page (no server, opens offline): growth of the capital against SPY (log scale) and drawdowns, with every line's value on hover; the headline table from the start and from 2017; returns per year; and each basket's latest holdings with what came in and went out. It is written under `data/`, so it stays local.

## Swing trading

Steps 3 and 4 hold a whole basket and rebalance it on a schedule. `factor.swing` trades the other way, like intraday-quant but held overnight: each stock is bought when its own signal fires and sold when one of its exit rules does, then the cash goes to the next signal.

- **Entry.** After each close, the setup flags candidates among that day's index members; the best-scored fill the free slots (10 by default) and are **bought at the next open**.
- **Size by risk.** Each position risks 1% of the equity if its initial stop is hit (`shares = 1% x equity / (entry - stop)`), capped at 20% of the equity and by the cash: the same per-position risk portfolio-monitor shows.
- **Exits**, checked every day, the first that applies wins:

| Exit | Rule | Fill |
|---|---|---|
| Stop | `--stop-atr` ATRs (14-day average true range) under the entry | at the stop if the day's low reaches it; **at the open if it gaps under** |
| Trailing stop | `--trail-atr` ATRs under the highest close since entry; only rises | the same |
| Target | `--target-atr` ATRs over the entry | at the target, or at the open on a gap up; if stop and target are both in one day's range, the stop is assumed |
| Time | `--max-days` trading days | next open |
| Signal | the setup's exit signal at a close | next open |
| Delisted | prices stop | last close |

The four setups, each with its own default exits (every threshold can be changed on the command line):

| Setup | Entry | Exit signal | Default exits |
|---|---|---|---|
| `breakout` | close at a new 50-day high, above the 200-day average | close under the 200-day average | stop 2 ATR, trailing 3 ATR |
| `pullback` | above the 200-day average, 2-day RSI under 10 | close above the 5-day average (the bounce) | stop 3 ATR, 10 days at most |
| `momentum` | in the top 50 members by 12-1 momentum | out of the top 100 | stop 3 ATR |
| `cross` | 50-day average crosses above the 200-day | the cross back | stop 3 ATR |

```
python -m factor swing --root data                                       # all four with their defaults, vs SPY
python -m factor swing --root data --setup breakout --stop-atr 1.5 --trail-atr 4 --positions 15
python -m factor swing --root data --setup pullback --target-atr 2 --max-days 5 --trades data/pullback.csv
```

It reports the usual growth and risk numbers against SPY, and the closed trades: how many a year, share of winners, average win and loss, profit factor, days held, share of the time invested, and how many ended on each exit.

Stops and targets are simulated on daily bars: a real stop order can fill worse in a fast market than the 5 bp slippage assumes, and the order of the high and the low inside a day is unknown (hence the stop-first rule). Changing thresholds until the numbers look good is fitting them to the past; the next step chooses them walk-forward, as intraday-quant did.

## Install and test

Requires Python 3.11 or newer.

```
pip install -e ".[dev,data]"       # data: yfinance, for the price download; intraday-quant comes from GitHub
pytest -q
ruff check .
```

## Layout

```
python/factor/
  universe.py    S&P 500 membership: download, renames and reused tickers (series), members on a date
  prices.py      daily prices and dividends from Yahoo, one parquet file per ticker
  tiingo.py      second source for delisted companies: paced downloads, split basis, fit to the memberships
  coverage.py    share of members with prices, per month and year; each membership full, partial or none
  panel.py       prices side by side on SPY's trading days; total-return index for ranking
  backtest.py    the portfolio engine: rebalance, costs, dividends after tax, delistings; hold and equal weight
  metrics.py     CAGR, volatility, Sharpe, drawdown, turnover, costs; beta and alpha against SPY; sub-periods
  momentum.py    12-1 momentum scores and the top or bottom basket
  dividends.py   ten years of dividend increases, known at each date; yield filter
  report.py      one HTML page: charts, tables, holdings
  swing.py       swing engine: per-stock entries, ATR stops, trailing stops, targets, time and signal exits
  setups.py      breakout, pullback, momentum rank and moving-average cross signals
  __main__.py    python -m factor universe | prices | fill | coverage | backtest | momentum | dividends | report | swing
tests/           pytest suite (a slice of the real membership file, a fake Yahoo)
```

## Limitations

- Prices for companies that left the index are partly missing (see The gap); results before the first well-covered year would be biased upward and are not reported as results.
- Reused tickers are detected by company name at the end of each rename chain. A company renamed without a `rename` entry in the change log, or two spellings of one company, could be split or merged wrongly; the coverage table lists every membership with its company and series for a manual check.
- Yahoo's data is free and unofficial: it has occasional errors (a missing dividend, a wrong split), which the data checks of step 2 will look for.
