"""Finds load runs whose measured window was disturbed by the host, not the
plugin, and moves them to .work/invalid/ so run-matrix.sh reruns them.

    python3 -I scripts/validate.py [--frozen-only] [runs dir]
    python3 -I scripts/validate.py [--frozen-only] --one <run dir>   # exit 1 if moved

A run is invalid when the server froze as a whole (a second with zero ticks
while the wall clock kept going, which is what a paused Docker VM or a
sleeping Mac looks like), when the measured window ran much longer than
asked, or when fewer than 85% of the bots were online on average.
"""
import csv
import json
import shutil
import sys
from pathlib import Path

BENCH = Path(__file__).resolve().parent.parent


def problems(run, frozen_only=False):
    meta = json.loads((run / "meta.json").read_text())
    rows = [r for r in csv.DictReader(open(run / "server" / "run" / "samples.csv")) if r["phase"] == "steady"]
    out = []
    if not rows:
        return ["no samples in the measured window"]
    zero = sum(1 for r in rows if int(r["ticks"]) == 0)
    if zero:
        out.append(f"{zero} seconds with no ticks (server frozen)")
    gaps = sum(1 for a, b in zip(rows, rows[1:]) if int(b["epoch_ms"]) - int(a["epoch_ms"]) > 2500)
    if gaps:
        out.append(f"{gaps} gaps in the probe's samples (whole VM paused)")
    if len(rows) > meta["measure_s"] * 1.1:
        out.append(f"window lasted {len(rows)} s instead of {meta['measure_s']} s")
    if frozen_only:
        return out
    # Bots leave and rejoin all the time, so judge the average, not the low.
    avg = sum(int(r["players"]) for r in rows) / len(rows)
    if avg < meta["players"] * 0.85:
        out.append(f"only {avg:.0f} of {meta['players']} players online on average")
    return out


def move_aside(run, found):
    invalid = run.parent.parent / "invalid"
    invalid.mkdir(parents=True, exist_ok=True)
    dest = invalid / run.name
    n = 1
    while dest.exists():
        n += 1
        dest = invalid / f"{run.name}.{n}"
    shutil.move(str(run), dest)
    (dest / "invalid.txt").write_text("\n".join(found) + "\n")
    print(f"invalid {run.name}: {'; '.join(found)} -> {dest}")


def main():
    args = sys.argv[1:]
    frozen_only = "--frozen-only" in args
    args = [a for a in args if a != "--frozen-only"]
    if args[:1] == ["--one"]:
        run = Path(args[1])
        found = problems(run, frozen_only)
        if found:
            move_aside(run, found)
            return 1
        print(f"ok {run.name}")
        return 0
    runs = Path(args[0]) if args else BENCH / ".work" / "runs"
    bad = 0
    for run in sorted(runs.glob("load-*")):
        if not (run / "meta.json").exists():
            continue
        found = problems(run, frozen_only)
        if found:
            bad += 1
            move_aside(run, found)
    print(f"{bad} invalid run(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
