# factor-quant

[![CI](https://github.com/Salvonix/factor-quant/actions/workflows/ci.yml/badge.svg)](https://github.com/Salvonix/factor-quant/actions/workflows/ci.yml)

factor-quant asks one question: do simple, well-known rules for choosing stocks beat buying the S&P 500, after the costs and taxes a real account pays?

The rules are **factors**: traits of a stock that, across many stocks, tend to explain why some do better than others. The first two tested are **momentum** (buy what rose most over the past year, skipping the last month) and **dividend growth** (companies that raised their dividend every year for ten years, which is mostly a quality filter). Each is a portfolio of S&P 500 stocks, rebalanced on a schedule and held for weeks or months, tested against holding SPY.

It follows [intraday-quant](https://github.com/Salvonix/intraday-quant), which found that no intraday strategy beats its costs on a retail account: every edge it found was smaller than the ~0.3% a round trip costs. Holding for months instead of minutes changes the arithmetic: the same cost against moves of several percent. Companion projects: [optlib-quant](https://github.com/Salvonix/optlib-quant) (option pricing) and [mmsim-quant](https://github.com/Salvonix/mmsim-quant) (a market-making simulator).

> Status: step 1 (data) in progress: the S&P 500 membership history and daily prices with dividends, and a coverage report of what the prices are missing.

## Plan

| Step | Status | What |
|---|---|---|
| 1. Data | In progress | S&P 500 members on each day since 1996; daily prices and dividends for every past and present member; coverage report |
| 2. Engine | | Monthly (or quarterly, yearly) rebalancing; moomoo fees and slippage (from intraday-quant); total returns with the US dividend tax taken off; SPY as the benchmark, with its dividends |
| 3. Momentum | | 12-month return skipping the last month; top 10-20% equal weight; crash periods; walk-forward choice of the variant |
| 4. Dividend growth | | Ten years of increases, known at each date; compared with momentum and SPY |
| 5. Report | | Equity curve against SPY, holdings and trades at each rebalance, as one HTML page |

## Survivorship bias, and why the universe changes over time

Testing a stock-picking rule on today's S&P 500 members quietly removes every company that was dropped, acquired or went bankrupt along the way. The test then picks only from survivors, and any rule looks better than it was. So the universe here is the index **as it was on each date**: on 2000-06-30 that includes Enron and the old General Motors, not Tesla.

The membership comes from [fja05680/sp500](https://github.com/fja05680/sp500) (MIT licence), pinned to one commit: one row per membership, with the ticker that traded at the time, the first day as a member and the first day no longer a member. 1,421 memberships of 1,340 tickers from 1996-01-02 to December 2026.

## Data

```
python -m factor universe --root data      # the membership history
python -m factor prices --root data        # daily prices and dividends from Yahoo (all past and present members, and SPY)
python -m factor coverage --root data      # what share of the members on each date have prices
```

Prices are stored one file per ticker, `data/prices/<TICKER>.parquet`: open, high, low, close (adjusted for splits, not for dividends), Yahoo's dividend-adjusted close for cross-checks, volume, dividends per share on the ex-date and splits. The backtest will compute total returns from the close and the dividends itself, so it can take the US withholding tax off each dividend. `--refresh` downloads everything again (Yahoo rewrites a stock's history when it splits); `--since 2010-01-01` limits the download to tickers that were members from that date on.

**The gap.** Yahoo has no history for many companies that left the index, and under a reused ticker it serves the current company (AAL was Alexander & Alexander in 1996 and is American Airlines today). The coverage report measures it: per year, the average and lowest share of the members with a price, the first year from which every month covers at least 95%, and (`--csv`) every membership marked full, partial or none. Tests start where coverage is high, and the results say what was missing. Fully survivorship-free prices need a paid source such as Norgate Data.

## Install and test

Requires Python 3.11 or newer.

```
pip install -e ".[dev,data]"       # data: yfinance, for the price download
pytest -q
ruff check .
```

## Layout

```
python/factor/
  universe.py    S&P 500 membership: download, members on a date, every member of a period
  prices.py      daily prices and dividends from Yahoo, one parquet file per ticker
  coverage.py    share of members with prices, per month and year; each membership full, partial or none
  __main__.py    python -m factor universe | prices | coverage
tests/           pytest suite (a slice of the real membership file, a fake Yahoo)
```

## Limitations

- Prices for companies that left the index are partly missing (see The gap); results before the first well-covered year would be biased upward and are not reported as results.
- A reused ticker whose current company traded during an earlier company's membership is not detected by dates alone; the coverage table lists every membership with the company name for a manual check.
- Yahoo's data is free and unofficial: it has occasional errors (a missing dividend, a wrong split), which the data checks of step 2 will look for.
