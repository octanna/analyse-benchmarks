"""Turns raw runs in .work/runs into result tables.

    python3 -I scripts/analyze.py [runs dir] [output dir]

Writes:
  <out>/runs.csv        one row per load run (every metric)
  <out>/startup.csv     one row per server start
  <out>/summary.json    medians and ranges per target and player count
  <out>/tables.md       the tables used in the write-up
"""
import csv
import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

BENCH = Path(__file__).resolve().parent.parent
RUNS = Path(sys.argv[1]) if len(sys.argv) > 1 else BENCH / ".work" / "runs"
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else BENCH / "results" / "latest"
OUT.mkdir(parents=True, exist_ok=True)

TARGETS = ["baseline", "analyse", "analysenet", "plan", "playerstats", "playtime"]
LABEL = {
    "baseline": "No plugin",
    "analyse": "Analyse",
    "analysenet": "analyse.net",
    "plan": "Plan",
    "playerstats": "PlayerStats",
    "playtime": "PlayTime",
}
# Your own jars (.cache/plugins/<name>.jar) show up under their file name.
# Names starting with "analyse-" are treated as builds of Analyse.
for d in sorted(RUNS.glob("*/meta.json")):
    t = json.loads(d.read_text())["target"]
    if t not in LABEL:
        TARGETS.append(t)
        LABEL[t] = t
ANALYSE = [t for t in TARGETS if t == "analyse" or t.startswith("analyse-")]
HOSTED = ANALYSE + ["analysenet"]  # send data to an API
# Extra runs with the mock API failing (INGEST_MODE=error or hang).
OUTAGE = [f"{a}-{m}" for a in ANALYSE for m in ("error", "hang")]
LABEL.update({f"{a}-error": f"{LABEL[a]}, API answering 503" for a in ANALYSE})
LABEL.update({f"{a}-hang": f"{LABEL[a]}, API stalled 30 s then 503" for a in ANALYSE})
# Name each plugin registers with the server. analyse.net's is also "Analyse".
PLUGIN_DIR = {**{a: "Analyse" for a in HOSTED}, "plan": "Plan", "playerstats": "PlayerStats", "playtime": "PlayTime"}
JAR = {
    **{t: BENCH / ".cache/plugins" / f"{t}.jar" for t in TARGETS},
    **{t: BENCH / ".cache/downloads" / p["file"]
       for t, p in json.loads((BENCH / "versions.lock.json").read_text())["plugins"].items()},
}
# Thread-name fragments that belong to each plugin (for CPU/alloc attribution
# outside the main thread). Bukkit async tasks run on shared
# "Craft Scheduler Thread" workers, which only plugins use in these runs.
PLUGIN_THREADS = {
    **{a: ["Analyse-", "HttpClient-", "OkHttp", "Craft Scheduler Thread"] for a in ANALYSE},
    "analysenet": ["analyse-", "Craft Scheduler Thread"],
    "plan": ["Plan", "Craft Scheduler Thread", "qtp", "Jetty", "HikariPool", "SQLite"],
    "playerstats": ["Craft Scheduler Thread", "PlayerStats", "ForkJoinPool"],
    "playtime": ["Craft Scheduler Thread", "PlayTime"],
}


def pct(sorted_vals, p):
    if not sorted_vals:
        return float("nan")
    k = (len(sorted_vals) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


def read_tsv_kv(path):
    out = {}
    if path.exists():
        for line in path.read_text().splitlines():
            parts = line.split("\t")
            if len(parts) >= 2:
                out[parts[0]] = parts[1:]
    return out


def read_epoch(path):
    """Epoch seconds from a marker file. macOS date has no %N, so older runs
    wrote whole seconds followed by a literal "3N"; whole seconds are enough
    to pick the ingest requests inside a 180 s window."""
    raw = path.read_text().strip()
    if raw.endswith("3N"):
        return int(raw[:-2])
    return int(raw) / 1000


def thread_delta(srv):
    start = {r["thread_id"]: r for r in csv.DictReader(open(srv / "threads-start.csv"))}
    rows = []
    for r in csv.DictReader(open(srv / "threads-end.csv")):
        a = start.get(r["thread_id"])
        cpu = int(r["cpu_ns"]) - (int(a["cpu_ns"]) if a else 0)
        alloc = int(r["alloc_bytes"]) - (int(a["alloc_bytes"]) if a else 0)
        rows.append((r["name"], max(cpu, 0), max(alloc, 0)))
    return rows


def load_run(run_dir):
    meta = json.loads((run_dir / "meta.json").read_text())
    srv = run_dir / "server" / "run"
    ticks = sorted(
        float(r["tick_ms"]) for r in csv.DictReader(open(srv / "ticks.csv")) if r["phase"] == "steady"
    )
    samples = [r for r in csv.DictReader(open(srv / "samples.csv")) if r["phase"] == "steady"]
    a, b = samples[0], samples[-1]
    dt = (int(b["epoch_ms"]) - int(a["epoch_ms"])) / 1000
    heap_used = [int(r["heap_used"]) for r in samples]
    gc = read_tsv_kv(srv / "gc.tsv")
    fp = {}
    if (srv / "footprint.tsv").exists():
        for r in csv.DictReader(open(srv / "footprint.tsv"), delimiter="\t"):
            fp[r["path"]] = (int(r["bytes"]), int(r["files"]))
    net = read_tsv_kv(run_dir / "net.tsv")

    def n(key):
        return int(net[key][0]) if key in net else 0

    steady_start = read_epoch(run_dir / "steady_start_ms")
    steady_end = read_epoch(run_dir / "steady_end_ms")
    req = body = hdr = events = 0
    total_req = total_bytes = 0
    for line in open(run_dir / "ingest" / "ingest.jsonl"):
        row = json.loads(line)
        total_req += 1
        total_bytes += row["header_bytes"] + row["body_bytes"]
        if steady_start <= row["t"] <= steady_end:
            req += 1
            body += row["body_bytes"]
            hdr += row["header_bytes"]
            events += row["events"] or 0
    threads = thread_delta(srv)
    plug_cpu = plug_alloc = 0
    frags = PLUGIN_THREADS.get(meta["target"], [])
    threads_matching = sum(1 for name, _, _ in threads if any(f in name for f in frags))
    for name, cpu, alloc in threads:
        if any(f in name for f in frags):
            plug_cpu += cpu
            plug_alloc += alloc
    bots = json.loads((run_dir / "bots" / "bots.json").read_text()) if (run_dir / "bots" / "bots.json").exists() else {}
    players = [int(r["players"]) for r in samples]
    plugin_dir = PLUGIN_DIR.get(meta["target"])
    statuses = defaultdict(int)
    for line in open(run_dir / "ingest" / "ingest.jsonl"):
        statuses[json.loads(line)["status"]] += 1
    return {
        "target": meta["target"] if meta.get("ingest_mode", "ok") == "ok" else f"{meta['target']}-{meta['ingest_mode']}",
        "players": meta["players"],
        "rep": meta["rep"],
        "measure_s": round(dt, 1),
        "avg_online": round(st.mean(players), 1),
        "tps": len(ticks) / dt,
        "mspt_mean": st.mean(ticks),
        "mspt_p50": pct(ticks, 0.50),
        "mspt_p95": pct(ticks, 0.95),
        "mspt_p99": pct(ticks, 0.99),
        "mspt_max": ticks[-1],
        "ticks_over_50ms": sum(1 for t in ticks if t > 50),
        "cpu_cores": (int(b["proc_cpu_ns"]) - int(a["proc_cpu_ns"])) / 1e9 / dt,
        "main_cpu_cores": (int(b["main_cpu_ns"]) - int(a["main_cpu_ns"])) / 1e9 / dt,
        "alloc_mb_s": (int(b["alloc_total"]) - int(a["alloc_total"])) / dt / 1e6,
        "heap_used_avg_mb": st.mean(heap_used) / 1e6,
        "heap_after_gc_mb": int(gc["loaded"][1]) / 1e6 if "loaded" in gc else float("nan"),
        "gc_count": int(b["gc_count"]) - int(a["gc_count"]),
        "gc_ms": int(b["gc_ms"]) - int(a["gc_ms"]),
        "threads": int(b["threads"]),
        "plugin_threads": threads_matching,
        "plugin_thread_cpu_ms_s": plug_cpu / 1e6 / dt,
        "plugin_thread_alloc_mb_s": plug_alloc / 1e6 / dt,
        "plugin_disk_bytes": fp.get(f"plugins/{plugin_dir}", (0, 0))[0] if plugin_dir else 0,
        "plugin_disk_files": fp.get(f"plugins/{plugin_dir}", (0, 0))[1] if plugin_dir else 0,
        "world_bytes": fp.get("world", (0, 0))[0],
        "ingest_requests_steady": req,
        "ingest_http_bytes_steady": body + hdr,
        "ingest_wire_bytes_steady": n("ingest_rx_steady_end") - n("ingest_rx_steady_start"),
        "ingest_events_steady": events,
        "ingest_requests_total": total_req,
        "ingest_http_bytes_total": total_bytes,
        "ingest_wire_bytes_total": n("ingest_rx_end") - n("ingest_rx_start"),
        "ingest_retries": total_req and sum(v for k, v in statuses.items() if k >= 400),
        "ingest_status_503": statuses.get(503, 0),
        "bot_joins": bots.get("joins"),
        "bot_errors": bots.get("errors"),
        "bot_kicks": sum((bots.get("kicks") or {}).values()),
    }


def load_startups(run_dir):
    target = json.loads((run_dir / "meta.json").read_text())["target"]
    rows = []
    for d in sorted((run_dir / "server").glob("start*")):
        if not d.is_dir():
            continue
        en = [l.split("\t") for l in (d / "enable.tsv").read_text().splitlines()]
        ns = {name: int(nano) for name, _, nano in en}
        done = None
        for line in (d / "latest.log").read_text(errors="replace").splitlines():
            if "Done (" in line:
                done = float(line.split("Done (")[1].split("s)")[0])
        plugin = PLUGIN_DIR.get(target)
        enable_ms = (ns[plugin] - ns["BenchProbe"]) / 1e6 if plugin and plugin in ns else 0.0
        gc = read_tsv_kv(d / "gc.tsv")
        rows.append({
            "target": target,
            "start": int(d.name.replace("start", "")),
            "enable_ms": enable_ms,
            "done_s": done,
            "idle_heap_after_gc_mb": int(gc["idle"][1]) / 1e6 if "idle" in gc else float("nan"),
        })
    return rows


def groups_rows(groups, target):
    return [r for (t, _), rows in groups.items() if t == target for r in rows]


def med_range(vals):
    vals = [v for v in vals if v == v]
    if not vals:
        return (float("nan"),) * 3
    return st.median(vals), min(vals), max(vals)


def main():
    loads, starts = [], []
    for d in sorted(RUNS.iterdir()):
        if not (d / "meta.json").exists():
            continue
        if d.name.startswith("load-"):
            try:
                loads.append(load_run(d))
            except Exception as e:  # keep going, report it
                print(f"skip {d.name}: {e}", file=sys.stderr)
        elif d.name.startswith("startup-"):
            starts.extend(load_startups(d))

    if loads:
        with open(OUT / "runs.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(loads[0].keys()))
            w.writeheader()
            w.writerows(loads)
    if starts:
        with open(OUT / "startup.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(starts[0].keys()))
            w.writeheader()
            w.writerows(starts)

    groups = defaultdict(list)
    for r in loads:
        groups[(r["target"], r["players"])].append(r)
    metrics = [k for k in loads[0] if k not in ("target", "players", "rep")] if loads else []
    summary = {"load": {}, "startup": {}, "jar_bytes": {}}
    for (t, p), rows in groups.items():
        summary["load"][f"{t}/{p}"] = {
            "runs": len(rows),
            **{m: dict(zip(("median", "min", "max"), med_range([r[m] for r in rows if r[m] is not None]))) for m in metrics},
        }
    # Each run compared with the no-plugin run of the same repetition (same
    # bot behaviour, close in time). "clear" means every single repetition
    # moved the same way; otherwise the difference is within the noise.
    base = {(r["players"], r["rep"]): r for r in groups_rows(groups, "baseline")}
    summary["vs_baseline"] = {}
    for (t, p), rows in groups.items():
        if t == "baseline":
            continue
        out = {}
        for m in ("mspt_mean", "mspt_p95", "cpu_cores", "main_cpu_cores", "alloc_mb_s", "heap_after_gc_mb"):
            d = [r[m] - base[(p, r["rep"])][m] for r in rows if (p, r["rep"]) in base]
            if d:
                out[m] = {"median": st.median(d), "min": min(d), "max": max(d), "runs": len(d),
                          "clear": len(d) >= 3 and (min(d) > 0 or max(d) < 0)}
        summary["vs_baseline"][f"{t}/{p}"] = out
    sg = defaultdict(list)
    for r in starts:
        sg[r["target"]].append(r)
    for t, rows in sg.items():
        first = [r for r in rows if r["start"] == 1]
        later = [r for r in rows if r["start"] > 1]
        summary["startup"][t] = {
            "first_enable_ms": first[0]["enable_ms"] if first else None,
            "first_done_s": first[0]["done_s"] if first else None,
            "restart_enable_ms": dict(zip(("median", "min", "max"), med_range([r["enable_ms"] for r in later]))),
            "restart_done_s": dict(zip(("median", "min", "max"), med_range([r["done_s"] for r in later]))),
            "idle_heap_after_gc_mb": dict(zip(("median", "min", "max"), med_range([r["idle_heap_after_gc_mb"] for r in rows]))),
        }
    for t, p in JAR.items():
        if p.exists():
            summary["jar_bytes"][t] = p.stat().st_size
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2))
    (OUT / "tables.md").write_text(render(summary))
    print(f"{len(loads)} load runs, {len(starts)} starts -> {OUT}")


def fmt(v, digits=1):
    if v is None or v != v:
        return "-"
    return f"{v:.{digits}f}"


def cell(s, m, digits=1):
    x = s.get(m)
    if not x:
        return "-"
    return f"{fmt(x['median'], digits)} ({fmt(x['min'], digits)} to {fmt(x['max'], digits)})"


def delta(summary, t, p, m, digits=1):
    s = summary["load"].get(f"{t}/{p}")
    base = summary["load"].get(f"baseline/{p}")
    if not s or not base:
        return "-"
    d = s[m]["median"] - base[m]["median"]
    return f"{'+' if d >= 0 else ''}{d:.{digits}f}"


def render(summary):
    players = sorted({int(k.split("/")[1]) for k in summary["load"]})
    lines = []
    lines.append("## Tick time under load\n")
    lines.append("Median of runs, with the range across runs in brackets. MSPT is milliseconds per tick (lower is better, 50 is the limit for 20 TPS).\n")
    for p in players:
        lines.append(f"### {p} players\n")
        lines.append("| Plugin | TPS | MSPT mean | MSPT p95 | MSPT p99 | Main thread CPU (cores) | Change in mean MSPT vs no plugin |")
        lines.append("|---|---|---|---|---|---|---|")
        for t in TARGETS:
            s = summary["load"].get(f"{t}/{p}")
            if not s:
                continue
            lines.append(
                f"| {LABEL[t]} | {cell(s, 'tps', 2)} | {cell(s, 'mspt_mean', 2)} | {cell(s, 'mspt_p95', 2)} | "
                f"{cell(s, 'mspt_p99', 2)} | {cell(s, 'main_cpu_cores', 3)} | "
                f"{'-' if t == 'baseline' else delta(summary, t, p, 'mspt_mean', 2)} |"
            )
        lines.append("")
    lines.append("## CPU and memory under load\n")
    for p in players:
        lines.append(f"### {p} players\n")
        lines.append("| Plugin | Process CPU (cores) | Allocation (MB/s) | Heap after full GC (MB) | Plugin's own threads CPU (ms/s) | Plugin's own threads allocation (MB/s) |")
        lines.append("|---|---|---|---|---|---|")
        for t in TARGETS:
            s = summary["load"].get(f"{t}/{p}")
            if not s:
                continue
            lines.append(
                f"| {LABEL[t]} | {cell(s, 'cpu_cores', 3)} | {cell(s, 'alloc_mb_s')} | {cell(s, 'heap_after_gc_mb')} | "
                f"{'-' if t == 'baseline' else cell(s, 'plugin_thread_cpu_ms_s', 2)} | "
                f"{'-' if t == 'baseline' else cell(s, 'plugin_thread_alloc_mb_s', 2)} |"
            )
        lines.append("")
    lines.append("## Difference from no plugin, run by run\n")
    lines.append("Each run minus the no-plugin run of the same repetition. Median, range, and whether every repetition agreed on the direction.\n")
    names = [("mspt_mean", "Mean tick (ms)", 2), ("cpu_cores", "Process CPU (cores)", 3), ("alloc_mb_s", "Allocation (MB/s)", 1), ("heap_after_gc_mb", "Heap after GC (MB)", 1)]
    lines.append("| Plugin | Players | " + " | ".join(n for _, n, _ in names) + " |")
    lines.append("|---|---|" + "---|" * len(names))
    for p in players:
        for t in TARGETS:
            d = summary["vs_baseline"].get(f"{t}/{p}")
            if d:
                lines.append(f"| {LABEL[t]} | {p} | " + " | ".join(
                    f"{cell(d, m, n)}, {'clear' if d[m]['clear'] else 'noise'}" if m in d else "-" for m, _, n in names) + " |")
    lines.append("")
    out_rows = [(t, p) for t in OUTAGE for p in players if summary["load"].get(f"{t}/{p}")]
    if out_rows:
        lines.append("## Analyse when the API is down\n")
        lines.append("| Case | Players | TPS | MSPT mean | MSPT p99 | Process CPU (cores) | Heap after full GC (MB) | Live threads | Plugin threads |")
        lines.append("|---|---|---|---|---|---|---|---|---|")
        ordered = []
        for t, p in out_rows:
            base = t.rsplit("-", 1)[0]
            if (base, p) not in ordered and summary["load"].get(f"{base}/{p}"):
                ordered.append((base, p))
            ordered.append((t, p))
        for t, p in ordered:
            s = summary["load"][f"{t}/{p}"]
            lines.append(
                f"| {LABEL[t]} | {p} | {cell(s, 'tps', 2)} | {cell(s, 'mspt_mean', 2)} | {cell(s, 'mspt_p99', 2)} | "
                f"{cell(s, 'cpu_cores', 3)} | {cell(s, 'heap_after_gc_mb')} | {cell(s, 'threads', 0)} | {cell(s, 'plugin_threads', 0)} |"
            )
        lines.append("")
    lines.append("## Startup\n")
    lines.append("| Plugin | Jar size | Enable time, first install (ms) | Enable time, restart (ms) | Server start, restart (s) | Idle heap after full GC (MB) |")
    lines.append("|---|---|---|---|---|---|")
    for t in TARGETS:
        s = summary["startup"].get(t)
        if not s:
            continue
        jar = summary["jar_bytes"].get(t)
        lines.append(
            f"| {LABEL[t]} | {'-' if not jar else f'{jar / 1e6:.2f} MB'} | {fmt(s['first_enable_ms'], 0)} | "
            f"{cell(s, 'restart_enable_ms', 0)} | {cell(s, 'restart_done_s', 2)} | {cell(s, 'idle_heap_after_gc_mb')} |"
        )
    lines.append("")
    lines.append("## Disk and network\n")
    lines.append("| Plugin | Players | Plugin data on disk after run | Files | Data sent off the server during the measured window | Requests per minute |")
    lines.append("|---|---|---|---|---|---|")
    for p in players:
        for t in TARGETS:
            if t == "baseline":
                continue
            s = summary["load"].get(f"{t}/{p}")
            if not s:
                continue
            secs = s["measure_s"]["median"]
            wire = s["ingest_wire_bytes_steady"]["median"]
            rpm = s["ingest_requests_steady"]["median"] / secs * 60 if secs else 0
            # The control container's RCON traffic also crosses this
            # interface, so subtract the no-plugin run's bytes.
            base = summary["load"].get(f"baseline/{p}")
            base_wire = base["ingest_wire_bytes_steady"]["median"] if base else 0
            if t in HOSTED:
                sent = f"{max(wire - base_wire, 0) / secs / 1024:.2f} KB/s"
            else:
                sent = "none"
            lines.append(
                f"| {LABEL[t]} | {p} | {s['plugin_disk_bytes']['median'] / 1e3:.1f} KB | {fmt(s['plugin_disk_files']['median'], 0)} | "
                f"{sent} | {fmt(rpm, 1) if t in HOSTED else '-'} |"
            )
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    main()
