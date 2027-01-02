import json
import re

import numpy as np
import pandas as pd
from intraday.backtest.costs import zero_cost

from factor import backtest, momentum, panel, report

DATES = pd.bdate_range("2019-01-01", "2021-12-31")


def frame(closes):
    closes = np.asarray(closes, float)
    return pd.DataFrame({"date": DATES[: len(closes)], "open": closes, "high": closes, "low": closes,
                         "close": closes, "adj_close": closes, "volume": 1000, "dividends": 0.0, "splits": 0.0})


def test_page_has_tables_chart_data_and_holdings():
    n = len(DATES)
    p = panel.build({"SPY": frame(100 * 1.0003 ** np.arange(n)), "A": frame(100 * 1.002 ** np.arange(n)),
                     "B": frame(100 * 0.999 ** np.arange(n)), "C<x>": frame(np.full(n, 100.0))})
    common = dict(start="2020-01-01", costs=zero_cost(), fractional=True)
    bench = backtest.run(p, backtest.hold("SPY"), name="hold SPY", **common)
    mom = backtest.run(p, momentum.momentum(top=2), name="momentum", **common)
    page = report.build([mom], bench, since="2021-01-01", settings="test", notes=["a note"])
    assert page.startswith("<!DOCTYPE html>")
    assert "From 2021-01-01" in page and "a note" in page
    assert "momentum: 2 holdings" in page and "A 50.0%" in page
    assert "C<x>" not in page                                    # names are escaped
    data = json.loads(re.search(r"const D=(\{.*?\});\n", page).group(1))
    assert [line["name"] for line in data["lines"]] == ["hold SPY", "momentum"]
    assert len(data["dates"]) == len(data["lines"][0]["value"]) == len(data["lines"][1]["drawdown"])
    assert data["dates"][-1] == str(bench.daily.index[-1].date())
    assert max(data["lines"][0]["drawdown"]) <= 0
