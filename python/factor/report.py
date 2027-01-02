# ruff: noqa: E501
# (the embedded page keeps its JavaScript lines whole)
"""One self-contained HTML page of a set of backtests: growth, drawdowns, years, holdings.

No server and no downloads: the numbers are embedded as JSON and drawn with a few lines of plain
JavaScript, so the file opens offline in any browser and can be kept next to the results it shows.
Hovering a chart shows every line's value on that date.
"""
from __future__ import annotations

import html
import json
import math
from datetime import datetime

import pandas as pd

from factor import metrics
from factor.backtest import Result

# categorical slots 1-5, light and dark (validated for adjacent lines on both surfaces)
LIGHT = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"]
DARK = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b"]

HEADLINE = [("cagr", "CAGR", "%"), ("volatility", "Volatility", "%"), ("sharpe", "Sharpe", ""),
            ("max_drawdown", "Max drawdown", "%"), ("worst_year", "Worst year", "%"),
            ("beta", "Beta", ""), ("turnover_per_year", "Turnover / yr", "%"), ("commission", "Commission", "$")]


def _fmt(v, unit: str) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "–"
    v = float(v)
    if unit == "%":
        return f"{v * 100:.1f}%"
    if unit == "$":
        return f"{v:,.0f}"
    return f"{v:.2f}"


def _headline(results: list[Result], bench: Result) -> str:
    table = metrics.table([r for r in results if r is not bench], bench)
    head = "".join(f"<th>{label}</th>" for _, label, _ in HEADLINE)
    rows = []
    for name, row in table.iterrows():
        cells = "".join(f"<td>{_fmt(row.get(k), u)}</td>" for k, _, u in HEADLINE)
        rows.append(f"<tr><th scope='row'>{html.escape(str(name))}</th>{cells}</tr>")
    return f"<table><thead><tr><th></th>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>"


def _yearly(results: list[Result]) -> str:
    y = metrics.yearly_returns(*results)
    head = "".join(f"<th>{html.escape(r.name)}</th>" for r in results)
    rows = []
    for year, row in y.iterrows():
        best = row.idxmax()
        cells = "".join(f"<td class='{'best' if c == best else ''}'>{row[c] * 100:.1f}%</td>" for c in y.columns)
        rows.append(f"<tr><th scope='row'>{year}</th>{cells}</tr>")
    return (f"<table class='years'><thead><tr><th>Year</th>{head}</tr></thead><tbody>{''.join(rows)}</tbody>"
            "</table><p class='note'>Bold: the best of the year.</p>")


def _holdings(r: Result, top: int = 25) -> str:
    if not r.targets:
        return ""
    d = max(r.targets)
    w = pd.Series(r.targets[d]).sort_values(ascending=False)
    if len(w) <= 1:
        return ""
    if len(w) > 200:                          # the whole index: a list would say nothing
        return f"<h3>{html.escape(r.name)}: {len(w)} holdings, signal of {d.date()}</h3>"
    shown = ", ".join(f"{html.escape(t)} {x * 100:.1f}%" for t, x in w.head(top).items())
    more = f" and {len(w) - top} more" if len(w) > top else ""
    prev = sorted(x for x in r.targets if x < d)
    change = ""
    if prev:
        before, after = set(r.targets[prev[-1]]), set(w.index)
        added, dropped = sorted(after - before), sorted(before - after)
        change = (f"<p class='note'>Since {prev[-1].date()}: in {', '.join(added) or 'none'}; "
                  f"out {', '.join(dropped) or 'none'}.</p>")
    return (f"<h3>{html.escape(r.name)}: {len(w)} holdings, signal of {d.date()}</h3>"
            f"<p>{shown}{more}</p>{change}")


def _series(results: list[Result], step: int = 5) -> dict:
    """Growth of the starting capital and drawdown, every ``step`` trading days (and the last day)."""
    idx = results[0].daily.index
    keep = list(range(0, len(idx), step))
    if keep[-1] != len(idx) - 1:
        keep.append(len(idx) - 1)
    dates = [idx[i].strftime("%Y-%m-%d") for i in keep]
    out = {"dates": dates, "lines": []}
    for r in results:
        v = r.daily["value"].reindex(idx)
        dd = v / v.cummax() - 1
        out["lines"].append({"name": r.name, "value": [round(float(v.iloc[i]), 2) for i in keep],
                             "drawdown": [round(float(dd.iloc[i]) * 100, 2) for i in keep]})
    return out


def build(results: list[Result], bench: Result, since=None, title: str = "factor-quant report",
          settings: str = "", notes: list[str] | None = None) -> str:
    """The HTML page. ``results`` include the benchmark (drawn first); ``since``: a second table from that day."""
    results = [bench, *[r for r in results if r is not bench]][:5]
    start, end = bench.daily.index[0].date(), bench.daily.index[-1].date()
    parts = [f"<h2>From {start} to {end}</h2>", _headline(results, bench)]
    if since is not None and pd.Timestamp(since) > pd.Timestamp(start):
        w = [metrics.window(r, since) for r in results]
        parts += [f"<h2>From {pd.Timestamp(since).date()}</h2>", _headline(w, w[0])]
    data = json.dumps(_series(results))
    notes_html = "".join(f"<li>{html.escape(n)}</li>" for n in (notes or []))
    holdings = "".join(_holdings(r) for r in results)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    css_light = "".join(f"--s{i + 1}:{c};" for i, c in enumerate(LIGHT))
    css_dark = "".join(f"--s{i + 1}:{c};" for i, c in enumerate(DARK))
    return PAGE.format(title=html.escape(title), settings=html.escape(settings), stamp=stamp,
                       tables="".join(parts), yearly=_yearly(results), holdings=holdings,
                       notes=notes_html, data=data, light=css_light, dark=css_dark)


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
:root{{color-scheme:light;--bg:#fff;--fg:#191919;--muted:#666;--grid:#e6e6e6;--line:#ccc;{light}}}
@media (prefers-color-scheme:dark){{:root{{color-scheme:dark;--bg:#191919;--fg:#efefef;--muted:#9c9c9c;
--grid:#333;--line:#555;{dark}}}}}
body{{margin:0 auto;max-width:1100px;padding:24px;background:var(--bg);color:var(--fg);
font:14px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}}
h1{{font-size:22px;margin:0 0 4px}} h2{{font-size:17px;margin:28px 0 8px}} h3{{font-size:14px;margin:16px 0 4px}}
.meta,.note{{color:var(--muted);font-size:12px}}
table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;margin:4px 0}}
th,td{{padding:4px 8px;border-bottom:1px solid var(--grid);text-align:right;white-space:nowrap}}
th[scope=row],thead th:first-child{{text-align:left}} thead th{{color:var(--muted);font-weight:500}}
td.best{{font-weight:700}} .wrap{{overflow-x:auto}}
.legend{{display:flex;flex-wrap:wrap;gap:14px;font-size:12px;margin:6px 0}}
.legend span::before{{content:"";display:inline-block;width:14px;height:3px;border-radius:2px;
margin-right:6px;vertical-align:middle;background:var(--c)}}
.chart{{position:relative}} svg{{width:100%;height:auto;display:block}}
.tip{{position:absolute;pointer-events:none;background:var(--bg);border:1px solid var(--line);border-radius:6px;
padding:6px 8px;font-size:12px;display:none;box-shadow:0 2px 8px rgba(0,0,0,.15);white-space:nowrap}}
.tip i{{display:inline-block;width:10px;height:3px;border-radius:2px;margin-right:6px;vertical-align:middle}}
ul{{padding-left:18px}}
</style></head><body>
<h1>{title}</h1>
<div class="meta">{settings} · generated {stamp}</div>
<ul class="note">{notes}</ul>
<h2>Growth of the starting capital (log scale)</h2>
<div class="legend" id="legend"></div>
<div class="chart" id="growth"></div>
<h2>Drawdown from the previous high</h2>
<div class="chart" id="dd"></div>
<div class="wrap">{tables}</div>
<h2>Return per calendar year</h2>
<div class="wrap">{yearly}</div>
<h2>Latest holdings</h2>
{holdings}
<script>
const D={data};
const css=n=>getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const color=i=>css("--s"+(i+1));
const legend=document.getElementById("legend");
D.lines.forEach((l,i)=>{{const s=document.createElement("span");s.textContent=l.name;
  s.style.setProperty("--c","var(--s"+(i+1)+")");legend.appendChild(s);}});
const t0=Date.parse(D.dates[0]),t1=Date.parse(D.dates[D.dates.length-1]);
const T=D.dates.map(d=>Date.parse(d));
function chart(id,key,log,fmt){{
  const el=document.getElementById(id),W=1000,H=log?360:220,L=64,R=150,Tp=10,B=26;
  const vals=D.lines.flatMap(l=>l[key]).filter(v=>v!=null&&isFinite(v));
  let lo=Math.min(...vals),hi=Math.max(...vals);
  if(!log){{hi=0;}}
  const f=log?Math.log:(v=>v),fl=f(log?lo*0.95:lo*1.05),fh=f(log?hi*1.05:hi);
  const x=t=>L+(t-t0)/(t1-t0)*(W-L-R), y=v=>Tp+(fh-f(v))/(fh-fl)*(H-Tp-B);
  let s=`<svg viewBox="0 0 ${{W}} ${{H}}" role="img" aria-label="${{id}} chart">`;
  const ticks=[];
  if(log){{let p=Math.pow(10,Math.floor(Math.log10(lo)));
    for(let m=p;m<=hi*1.05;m*=10)for(const k of[1,2,5])if(m*k>=lo*0.95&&m*k<=hi*1.05)ticks.push(m*k);}}
  else{{const st=lo<-40?10:5;for(let v=0;v>=lo*1.05;v-=st)ticks.push(v);}}
  ticks.forEach(v=>{{s+=`<line x1="${{L}}" x2="${{W-R}}" y1="${{y(v)}}" y2="${{y(v)}}" stroke="var(--grid)"/>`+
    `<text x="${{L-6}}" y="${{y(v)+4}}" text-anchor="end" font-size="11" fill="var(--muted)">${{fmt(v)}}</text>`;}});
  for(let yr=new Date(t0).getFullYear()+1;yr<=new Date(t1).getFullYear();yr++){{
    const t=Date.parse(yr+"-01-01");if(yr%2)continue;
    s+=`<text x="${{x(t)}}" y="${{H-8}}" text-anchor="middle" font-size="11" fill="var(--muted)">${{yr}}</text>`;}}
  const ends=[];
  D.lines.forEach((l,i)=>{{let d="";l[key].forEach((v,j)=>{{if(v==null)return;d+=(d?"L":"M")+x(T[j]).toFixed(1)+","+y(v).toFixed(1);}});
    s+=`<path d="${{d}}" fill="none" stroke="${{color(i)}}" stroke-width="2" stroke-linejoin="round"/>`;
    const last=l[key][l[key].length-1];ends.push({{i,y:y(last),v:last}});}});
  if(log){{ends.sort((a,b)=>a.y-b.y);for(let k=1;k<ends.length;k++)if(ends[k].y-ends[k-1].y<14)ends[k].y=ends[k-1].y+14;
    ends.forEach(e=>{{s+=`<text x="${{W-R+6}}" y="${{e.y+4}}" font-size="11" fill="var(--fg)">`+
      `<tspan fill="${{color(e.i)}}">■</tspan> ${{fmt(e.v)}}</text>`;}});}}
  s+=`<line id="${{id}}x" y1="${{Tp}}" y2="${{H-B}}" stroke="var(--muted)" stroke-dasharray="3 3" visibility="hidden"/>`;
  s+=`<rect x="${{L}}" y="0" width="${{W-L-R}}" height="${{H}}" fill="transparent"/></svg><div class="tip"></div>`;
  el.innerHTML=s;
  const svg=el.querySelector("svg"),tip=el.querySelector(".tip"),cross=el.querySelector("#"+id+"x");
  function hide(){{tip.style.display="none";cross.setAttribute("visibility","hidden");}}
  svg.addEventListener("pointermove",e=>{{const r=svg.getBoundingClientRect(),px=(e.clientX-r.left)/r.width*W;
    if(px<L||px>W-R)return hide();const t=t0+(px-L)/(W-L-R)*(t1-t0);
    let j=0;while(j<T.length-1&&T[j+1]<=t)j++;
    cross.setAttribute("x1",x(T[j]));cross.setAttribute("x2",x(T[j]));cross.setAttribute("visibility","visible");
    const rows=D.lines.map((l,i)=>({{i,n:l.name,v:l[key][j]}})).sort((a,b)=>b.v-a.v);
    tip.innerHTML=`<b>${{D.dates[j]}}</b><br>`+rows.map(o=>`<i style="background:${{color(o.i)}}"></i>${{o.n}}: ${{fmt(o.v)}}`).join("<br>");
    tip.style.display="block";const left=(x(T[j])/W)*r.width;
    tip.style.left=(left>r.width/2?left-tip.offsetWidth-12:left+12)+"px";tip.style.top="8px";}});
  svg.addEventListener("pointerleave",hide);
}}
const money=v=>v>=1e6?"$"+(v/1e6).toFixed(v>=1e7?0:1)+"M":"$"+Math.round(v/1e3)+"k";
function draw(){{chart("growth","value",true,money);chart("dd","drawdown",false,v=>v.toFixed(0)+"%");}}
draw();matchMedia("(prefers-color-scheme: dark)").addEventListener("change",draw);
</script></body></html>
"""
