#!/usr/bin/env bash
# The benchmark: a startup series per target, the load matrix, then the
# Analyse outage runs. One run at a time, in a shuffled (fixed seed) order so
# slow drift on the host does not always land on the same plugin.
# Finished runs (meta.json present) are skipped, so it can be resumed.
#
#   PROFILE=publish ./scripts/run-matrix.sh # ~3 h:   200 players, 5 runs each, for published numbers
#   PROFILE=quick ./scripts/run-matrix.sh   # ~20 min: 200 players, 1 run each
#   PROFILE=short ./scripts/run-matrix.sh   # ~90 min: 100 and 200 players, 2 runs each
#   PROFILE=full  ./scripts/run-matrix.sh   # ~5 h:   20, 100 and 200 players, 3 runs each
#
# Any setting below can still be overridden, e.g. TARGETS="baseline plan".
# Each profile writes to its own folder, .work/<profile>/runs.
#
# Exit codes: 0 done, 3 the Docker daemon went away (rerun to resume, or use
# supervise.sh, which does that for you), 4 other containers are running,
# 130 stopped by a signal.
set -uo pipefail
source "$(dirname "$0")/lib.sh"

PROFILE="${PROFILE:-full}"
ALL_TARGETS="baseline analyse analysenet plan playerstats playtime"
d_out_targets=""; d_out_modes=""; d_out_players=200; d_out_reps=0; d_out_meas=0
case "$PROFILE" in
  publish)
    d_players="200"; d_reps=5; d_starts=6; d_warm=90; d_meas=120; d_strict=1 ;;
  full)
    d_players="20 100 200"; d_reps=3; d_starts=5; d_warm=90; d_meas=180
    d_out_targets="analyse"; d_out_modes="error hang"; d_out_players=100; d_out_reps=2; d_out_meas=180
    d_strict=1 ;;
  short)
    d_players="100 200"; d_reps=2; d_starts=1; d_warm=30; d_meas=60
    d_out_targets="analyse"; d_out_modes="error hang"; d_out_players=100; d_out_reps=1; d_out_meas=60
    d_strict=1 ;;
  quick)
    d_players="200"; d_reps=1; d_starts=1; d_warm=15; d_meas=30
    d_out_targets="analyse"; d_out_modes="error"; d_out_players=200; d_out_reps=1; d_out_meas=30
    d_strict=0
    export BOT_JOIN_PER_SEC="${BOT_JOIN_PER_SEC:-10}" POST_S="${POST_S:-5}" STARTUP_SETTLE_S="${STARTUP_SETTLE_S:-10}" ;;
  *) echo "unknown PROFILE $PROFILE (publish, full, short, quick)" >&2; exit 2 ;;
esac

TARGETS="${TARGETS:-$ALL_TARGETS}"
PLAYERS="${PLAYERS:-$d_players}"
REPS="${REPS:-$d_reps}"
STARTS="${STARTS:-$d_starts}"
SKIP_STARTUP="${SKIP_STARTUP:-0}"
OUTAGE_TARGETS="${OUTAGE_TARGETS-$d_out_targets}"
OUTAGE_MODES="${OUTAGE_MODES:-$d_out_modes}"
OUTAGE_PLAYERS="${OUTAGE_PLAYERS:-$d_out_players}"
OUTAGE_REPS="${OUTAGE_REPS:-$d_out_reps}"
# 1: also redo runs with too few players online. 0: only runs that froze.
STRICT="${STRICT:-$d_strict}"
export WARMUP_S="${WARMUP_S:-$d_warm}" MEASURE_S="${MEASURE_S:-$d_meas}"
export RUNS="${RUNS:-$WORK/$PROFILE/runs}"
OUT_DIR="$(dirname "$RUNS")"
mkdir -p "$RUNS"
LOG="$OUT_DIR/matrix.log"

# Matrix-level messages go to the terminal and to matrix.log, so a stop is
# always visible in the log that is being watched.
mlog() { log "$@"; printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*" >>"$LOG"; }

docker_up() { docker info >/dev/null 2>&1; }

# Exit code 3: the Docker daemon went away. Nothing is marked as failed, so
# rerunning this script resumes from the interrupted run.
require_docker() {
  if ! docker_up; then
    mlog "ABORT: the Docker daemon is not reachable ($1). Start Docker (for OrbStack: orbctl start) and rerun this script to resume."
    exit 3
  fi
}

trap 'mlog "ABORT: matrix stopped by a signal"; exit 130' INT TERM HUP

shuffle() { python3 -I -c 'import random,sys; r=random.Random(int(sys.argv[1])); x=sys.argv[2:]; r.shuffle(x); print(" ".join(x))' "$@"; }

# run <id> <run-one args...>
# Up to two tries. A load run the host disturbed (frozen VM, sleeping Mac) is
# moved to invalid/ by validate.py and redone once.
run() {
  local id="$1"; shift
  if [[ -f "$RUNS/$id/meta.json" ]]; then log "skip $id (done)"; return 0; fi
  require_docker "before $id"
  local attempt flags=()
  [[ "$STRICT" == 1 ]] || flags=(--frozen-only)
  for attempt in 1 2; do
    if "$BENCH/scripts/run-one.sh" "$@" >>"$LOG" 2>&1; then
      [[ "$1" == load ]] || return 0
      if python3 -I "$BENCH/scripts/validate.py" ${flags[@]+"${flags[@]}"} --one "$RUNS/$id" >>"$LOG" 2>&1; then return 0; fi
      mlog "DISTURBED $id (attempt $attempt): moved to invalid/, see $LOG"
    else
      # A run that failed because Docker died is not the run's fault: stop
      # here instead of retrying and recording it as failed.
      require_docker "during $id"
      require_idle_docker || { mlog "ABORT: other containers started during $id. Rerun to resume."; exit 4; }
      mlog "FAILED $id (attempt $attempt), see $LOG"
    fi
  done
  echo "$id" >> "$OUT_DIR/failed.txt"
}

require_docker "at start"
require_idle_docker || { mlog "ABORT: Docker is busy with other containers"; exit 4; }
for t in $TARGETS $OUTAGE_TARGETS; do
  jar="$(target_jar "$t")" || { mlog "ABORT: unknown target $t"; exit 2; }
  [[ -z "$jar" || -f "$jar" ]] || { mlog "ABORT: $jar is missing, run scripts/prepare.sh"; exit 2; }
done
# The bot and mock API code is baked into the images, so rebuild in case it changed.
docker build --network host -q -t analyse-${BENCH_TAG}-bots "$BENCH/bots" >/dev/null
docker build --network host -q -t analyse-${BENCH_TAG}-ingest "$BENCH/mock-ingest" >/dev/null
mlog "matrix started: profile $PROFILE, pid $$, runs in $RUNS"

if [[ "$SKIP_STARTUP" != 1 ]]; then
  for t in $(shuffle 7 $TARGETS); do
    mlog "startup $t"
    run "startup-$t" startup "$t" "$STARTS"
  done
fi

for rep in $(seq 1 "$REPS"); do
  for p in $PLAYERS; do
    for t in $(shuffle $((rep * 100 + p)) $TARGETS); do
      mlog "load $t p=$p rep=$rep"
      run "load-$t-p$p-r$rep" load "$t" "$p" "$rep"
    done
  done
done

if [[ -n "$OUTAGE_TARGETS" ]]; then
  export MEASURE_S="${OUTAGE_MEASURE_S:-$d_out_meas}"
  for rep in $(seq 1 "$OUTAGE_REPS"); do
    for mode in $OUTAGE_MODES; do
      for t in $OUTAGE_TARGETS; do
        mlog "outage $t mode=$mode p=$OUTAGE_PLAYERS rep=$rep"
        export INGEST_MODE="$mode"
        run "load-$t-$mode-p$OUTAGE_PLAYERS-r$rep" load "$t" "$OUTAGE_PLAYERS" "$rep"
        unset INGEST_MODE
      done
    done
  done
fi
mlog "matrix finished"
