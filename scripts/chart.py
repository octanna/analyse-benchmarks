"""Builds a self-contained HTML report from summary.json.

    python3 -I scripts/chart.py [results dir]

Reads <dir>/summary.json (written by analyze.py) and writes <dir>/report.html.
An optional <dir>/note.txt is added to "How we tested", for example the hardware.
"""
import html
import json
import sys
from pathlib import Path

BENCH = Path(__file__).resolve().parent.parent
DIR = Path(sys.argv[1]) if len(sys.argv) > 1 else BENCH / "results" / "latest"
S = json.loads((DIR / "summary.json").read_text())
# A results folder can keep its own copy, so later pins do not relabel it.
LOCK_FILE = DIR / "versions.lock.json"
LOCK = json.loads((LOCK_FILE if LOCK_FILE.exists() else BENCH / "versions.lock.json").read_text())
LOAD, ST, JARS = S.get("load", {}), S.get("startup", {}), S.get("jar_bytes", {})

LABEL = {"analyse": "Analyse", "analysenet": "analyse.net", "plan": "Plan",
         "playerstats": "PlayerStats", "playtime": "PlayTime", "baseline": "No plugin"}
present = {k.split("/")[0] for k in LOAD} | set(ST)
for t in sorted(present - set(LABEL)):
    if not t.endswith(("-error", "-hang")):
        LABEL[t] = t
ORDER = [t for t in LABEL if t in present]
PLAYERS = sorted({int(k.split("/")[1]) for k in LOAD if k.split("/")[0] in ORDER})
HOSTED = ("analyse", "analysenet")


def stat(d, key, scale=1):
    x = (d or {}).get(key)
    if not x:
        return None
    return tuple(x[k] * scale for k in ("median", "min", "max"))


def chart(title, rows, fmt, note="", show_range=False):
    """rows: (target, (median, min, max) or None). None is printed as "None"."""
    if not rows:
        return ""
    if not show_range:
        rows = sorted(rows, key=lambda r: (r[0] == "baseline", r[1][0] if r[1] else 0))
    top = max((r[1][2] if show_range else r[1][0]) for r in rows if r[1]) or 1
    items = []
    for t, v in rows:
        cls = {"analyse": "me", "baseline": "base"}.get(t, "")
        value, width, line, sub = "None", 0, "", ""
        if v:
            value, width = fmt(v[0]), max(v[0] / top * 100, 0.6)
            if show_range and v[2] > v[1]:
                line = f'<i style="left:{v[1] / top * 100:.2f}%;width:{(v[2] - v[1]) / top * 100:.2f}%"></i>'
                sub = f"<small>{fmt(v[1])} to {fmt(v[2])}</small>"
        items.append(f'<li class="{cls}"><span>{html.escape(LABEL[t])}</span><b>{value}{sub}</b>'
                     f'<div><u style="width:{width:.2f}%"></u>{line}</div></li>')
    note = f"<p>{note}</p>" if note else ""
    return f'<section><h2>{title}</h2>{note}<ol>{"".join(items)}</ol></section>'


def startup(t):
    d = ST.get(t, {})
    return stat(d, "restart_enable_ms") or ((d["first_enable_ms"],) * 3 if d.get("first_enable_ms") else None)


starts = [(t, startup(t)) for t in ORDER if t != "baseline" and startup(t)]
sections = [
    chart("Startup", starts, lambda v: f"{v:,.0f} ms", "How long the plugin takes to turn on."),
    chart("Download size", [(t, (JARS[t] / 1e6,) * 3) for t in ORDER if t in JARS], lambda v: f"{v:,.2f} MB"),
]
for p in PLAYERS:
    suffix = f", {p} players" if len(PLAYERS) > 1 else ""
    runs = [(t, LOAD[f"{t}/{p}"]) for t in ORDER if f"{t}/{p}" in LOAD]
    ranged = any(d["runs"] > 1 for _, d in runs)
    lines = " The lines show the range across runs." if ranged else ""

    def rows(key, scale=1):
        return [(t, stat(d, key, scale)) for t, d in runs if stat(d, key, scale)]

    sections += [
        chart("Data sent per run" + suffix,
              [(t, stat(d, "ingest_http_bytes_total", 0.001) if t in HOSTED else None) for t, d in runs if t != "baseline"],
              lambda v: f"{v:,.0f} KB"),
        chart("Tick time" + suffix, rows("mspt_mean"), lambda v: f"{v:,.1f} ms",
              "A server starts to lag above 50 ms." + lines, ranged),
        chart("CPU cores used" + suffix, rows("cpu_cores"), lambda v: f"{v:,.2f}", "Whole server.", ranged),
        chart("Memory" + suffix, rows("heap_after_gc_mb"), lambda v: f"{v:,.0f} MB", "Whole server.", ranged),
    ]

# The headline only claims what these results show.
title = "Analytics plugin benchmark"
if starts and min(starts, key=lambda r: r[1][0])[0] == "analyse":
    title = f"Analyse starts in {startup('analyse')[0]:,.0f} milliseconds, the fastest of the {len(starts)} plugins tested"
sub = ""
if PLAYERS:
    tps = [d["tps"]["min"] for k, d in LOAD.items() if k.endswith(f"/{PLAYERS[-1]}") and k.split("/")[0] in ORDER]
    if tps and min(tps) >= 19.9:
        sub = f"<p>With {PLAYERS[-1]} players online, the server still held a full 20 TPS in every run.</p>"

top = LOAD.get(f"analyse/{PLAYERS[-1]}") if PLAYERS else None
method = f"Paper {LOCK['minecraft']} with 4 CPU cores and 3 GB of memory. Each plugin ran alone with default settings."
if top:
    method += f" {PLAYERS[-1]} bots, {top['runs']} runs per plugin, {top['measure_s']['median']:.0f} seconds measured per run."
versions = ", ".join(f"{LABEL[t]} {LOCK['plugins'][t]['version']}" for t in ORDER if t in LOCK.get("plugins", {}))
note = (DIR / "note.txt").read_text().strip() if (DIR / "note.txt").exists() else ""
method = " ".join(filter(None, [method, note, f"{versions}." if versions else ""]))

page = f"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Analyse Plugin Benchmark</title>
<style>
:root {{
  color-scheme: light dark;
  --fg: light-dark(#0f172a, #f4f6f8);
  --text: light-dark(#334155, #d5dae1);
  --muted: light-dark(#64748b, #97a1ae);
  --track: light-dark(#f1f3f6, #1c232b);
  --bar: light-dark(#c9ced6, #46505c);
  --brand: light-dark(#157396, #5cc2e8);
}}
body {{ margin: 0; background: light-dark(#fff, #11161c); color: var(--text); font: 15px/1.5 "Beausite Classic", ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif; }}
main {{ max-width: 720px; margin: 0 auto; padding: 16px 16px 40px; }}
header {{ background: #082e3d; color: #f8fdfe; border-radius: 12px; padding: 32px 24px; }}
header .mark {{ color: #8ed5ee; font-weight: 600; margin: 0 0 20px; }}
h1 {{ font-size: clamp(28px, 6vw, 40px); line-height: 1.12; letter-spacing: -.02em; margin: 0; }}
header h1 + p {{ margin: 12px 0 0; }}
h2 {{ color: var(--fg); font-size: 20px; letter-spacing: -.01em; margin: 40px 0 4px; }}
section > p {{ margin: 0; font-size: 14px; color: var(--muted); }}
ol {{ list-style: none; padding: 0; margin: 14px 0 0; display: grid; gap: 12px; }}
li {{ display: grid; grid-template-columns: 1fr auto; gap: 4px 12px; align-items: baseline; }}
b {{ font-weight: 600; color: var(--fg); text-align: right; font-variant-numeric: tabular-nums; }}
small {{ font-weight: 400; color: var(--muted); margin-left: 8px; }}
li div {{ grid-column: 1 / -1; position: relative; height: 8px; border-radius: 4px; background: var(--track); }}
u {{ position: absolute; inset: 0 auto 0 0; border-radius: 4px; background: var(--bar); }}
i {{ position: absolute; top: 3px; height: 2px; background: var(--muted); }}
.me span, .me b {{ color: var(--brand); font-weight: 600; }}
.me u {{ background: var(--brand); }}
.base span {{ color: var(--muted); }}
a {{ color: var(--brand); }}
footer {{ margin-top: 40px; font-size: 14px; }}
</style>
<main>
<header>
<p class="mark">Analyse</p>
<h1>{title}</h1>
{sub}
</header>
{"".join(sections)}
<section><h2>How we tested</h2><p>{html.escape(method)}</p></section>
<footer><a href="https://www.useanalyse.com/blog/plugin-benchmark">Read the post</a> · <a href="https://github.com/octanna/analyse-benchmarks">Run it yourself</a></footer>
</main>
"""
(DIR / "report.html").write_text(page)
print(DIR / "report.html")
