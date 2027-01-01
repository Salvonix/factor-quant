# factor-quant

[![CI](https://github.com/Salvonix/factor-quant/actions/workflows/ci.yml/badge.svg)](https://github.com/Salvonix/factor-quant/actions/workflows/ci.yml)

factor-quant asks one question: do simple, well-known rules for choosing stocks beat buying the S&P 500, after the costs and taxes a real account pays?

The rules are **factors**: traits of a stock that, across many stocks, tend to explain why some do better than others. The first two tested are **momentum** (buy what rose most over the past year, skipping the last month) and **dividend growth** (companies that raised their dividend every year for ten years, which is mostly a quality filter). Each is a portfolio of S&P 500 stocks, rebalanced on a schedule and held for weeks or months, tested against holding SPY.

It follows [intraday-quant](https://github.com/Salvonix/intraday-quant), which found that no intraday strategy beats its costs on a retail account: every edge it found was smaller than the ~0.3% a round trip costs. Holding for months instead of minutes changes the arithmetic: the same cost against moves of several percent. Companion projects: [optlib-quant](https://github.com/Salvonix/optlib-quant) (option pricing) and [mmsim-quant](https://github.com/Salvonix/mmsim-quant) (a market-making simulator).

> Status: step 1 (data) and step 2 (engine) built: the S&P 500 membership history, daily prices with dividends, a coverage report, and a portfolio engine with moomoo costs and dividend tax. Next: momentum, once the coverage report says from which year the data can be trusted.

## Plan

| Step | Status | What |
|---|---|---|
| 1. Data | Done | S&P 500 members on each day since 1996; daily prices and dividends from Yahoo, delisted companies from Tiingo; coverage report; RSP as a check on what is still missing |
| 2. Engine | Done | Monthly (or quarterly, yearly) rebalancing; moomoo fees and slippage (from intraday-quant); total returns with the US dividend tax taken off; SPY as the benchmark, with its dividends |
| 3. Momentum | | 12-month return skipping the last month; top 10-20% equal weight; crash periods; walk-forward choice of the variant |
| 4. Dividend growth | | Ten years of increases, known at each date; compared with momentum and SPY |
| 5. Report | | Equity curve against SPY, holdings and trades at each rebalance, as one HTML page |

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
  metrics.py     CAGR, volatility, Sharpe, drawdown, turnover, costs; beta and alpha against SPY
  __main__.py    python -m factor universe | prices | coverage | backtest
tests/           pytest suite (a slice of the real membership file, a fake Yahoo)
```

## Limitations

- Prices for companies that left the index are partly missing (see The gap); results before the first well-covered year would be biased upward and are not reported as results.
- Reused tickers are detected by company name at the end of each rename chain. A company renamed without a `rename` entry in the change log, or two spellings of one company, could be split or merged wrongly; the coverage table lists every membership with its company and series for a manual check.
- Yahoo's data is free and unofficial: it has occasional errors (a missing dividend, a wrong split), which the data checks of step 2 will look for.
