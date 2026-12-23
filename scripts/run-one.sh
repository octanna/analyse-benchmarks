#!/usr/bin/env bash
# One benchmark run.
#
#   run-one.sh load    <target> <players> <rep>   # bots join, measured steady window
#   run-one.sh startup <target> <starts>          # cold install, then restarts, no players
#
# Targets: baseline, analyse, analysenet, plan, playerstats, playtime, or the
# name of a jar in .cache/plugins/.
# Results go to $RUNS/<run id>/ (default .work/runs).
set -euo pipefail
source "$(dirname "$0")/lib.sh"

MODE="$1"; TARGET="$2"
WARMUP_S="${WARMUP_S:-60}"
MEASURE_S="${MEASURE_S:-180}"
INGEST_DELAY_MS="${INGEST_DELAY_MS:-60}"

JAR="$(target_jar "$TARGET")" || { echo "unknown target $TARGET" >&2; exit 2; }
# Plan downloads its database driver on first start; runs are offline, so it
# gets the copy prepare.sh cached.
LIB_DIR=""; [[ "$TARGET" == plan ]] && LIB_DIR=Plan
# Config overrides. Other builds of Analyse (analyse-*) share the Analyse config.
TARGET_CFG="$BENCH/configs/targets/$TARGET"
[[ ! -d "$TARGET_CFG" && "$TARGET" == analyse-* ]] && TARGET_CFG="$BENCH/configs/targets/analyse"
[[ -d "$TARGET_CFG" ]] || TARGET_CFG="$BENCH/configs/targets/baseline"

if [[ "$MODE" == load ]]; then
  PLAYERS="$3"; REP="$4"
  RUN_ID="load-${TARGET}-p${PLAYERS}-r${REP}"
  [[ "${INGEST_MODE:-ok}" != ok ]] && RUN_ID="load-${TARGET}-${INGEST_MODE}-p${PLAYERS}-r${REP}"
else
  STARTS="${3:-5}"
  RUN_ID="startup-${TARGET}"
fi
RUN_DIR="${RUNS:-$WORK/runs}/$RUN_ID"
rm -rf "$RUN_DIR"
mkdir -p "$RUN_DIR/server" "$RUN_DIR/ingest" "$RUN_DIR/bots" "$RUN_DIR/jars"
cp "$CACHE/plugins/bench-probe.jar" "$RUN_DIR/jars/"
[[ -n "$JAR" ]] && cp "$JAR" "$RUN_DIR/jars/"

require_idle_docker || exit 4

cleanup() {
  docker rm -f ${BENCH_TAG}-bots ${BENCH_TAG}-server ${BENCH_TAG}-ingest >/dev/null 2>&1 || true
}
cleanup
trap cleanup EXIT
ensure_network
docker volume rm -f ${BENCH_TAG}-data >/dev/null 2>&1 || true
docker volume create ${BENCH_TAG}-data >/dev/null

# Mock ingest, also used as the RCON control host. Started for every target
# so each run has the same set of containers.
start_ingest() {
  local attempt
  for attempt in 1 2 3; do
    docker rm -f ${BENCH_TAG}-ingest >/dev/null 2>&1 || true
    docker run -d --name ${BENCH_TAG}-ingest --network "$NET" --network-alias ingest.mock \
      --cpuset-cpus "$AUX_CPUS" \
      -e INGEST_DELAY_MS="$INGEST_DELAY_MS" -e INGEST_MODE="${INGEST_MODE:-ok}" \
      -v "$CACHE/certs:/certs:ro" -v "$RUN_DIR/ingest:/out" \
      analyse-${BENCH_TAG}-ingest >/dev/null
    sleep 2
    if [[ "$(docker inspect -f '{{.State.Running}}' ${BENCH_TAG}-ingest)" == true ]]; then return 0; fi
    docker logs ${BENCH_TAG}-ingest >&2 || true
  done
  echo "mock ingest would not start" >&2
  return 1
}
start_ingest

net_rx() { docker exec ${BENCH_TAG}-ingest cat /sys/class/net/eth0/statistics/rx_bytes; }
net_tx() { docker exec ${BENCH_TAG}-ingest cat /sys/class/net/eth0/statistics/tx_bytes; }

start_server() {
  local tag="$1"
  docker rm -f ${BENCH_TAG}-server >/dev/null 2>&1 || true
  docker run -d --name ${BENCH_TAG}-server --network "$NET" \
    --cpuset-cpus "$SERVER_CPUS" --memory "$SERVER_MEM" --memory-swap "$SERVER_MEM" \
    -e SERVER_HEAP="$SERVER_HEAP" -e RUN_TAG="$tag" -e LIB_DIR="$LIB_DIR" -e JFR="${JFR:-0}" \
    -v "$CACHE/runtime-libs:/libs:ro" \
    -v "$CACHE/template:/template:ro" \
    -v "$RUN_DIR/jars:/jars:ro" \
    -v "$TARGET_CFG:/target:ro" \
    -v "$CACHE/certs:/certs:ro" \
    -v "$BENCH/scripts/server-entry.sh:/entry.sh:ro" \
    -v ${BENCH_TAG}-data:/data \
    -v "$RUN_DIR/server:/out" \
    "$JRE_IMAGE" bash /entry.sh >/dev/null
  for _ in $(seq 1 300); do
    if docker logs ${BENCH_TAG}-server 2>&1 | grep 'Done (' >/dev/null; then return 0; fi
    if [[ "$(docker inspect -f '{{.State.Running}}' ${BENCH_TAG}-server)" != true ]]; then
      docker logs ${BENCH_TAG}-server 2>&1 | tail -40 >&2
      echo "server exited during startup" >&2
      return 1
    fi
    sleep 1
  done
  echo "server did not start in 300s" >&2
  return 1
}

stop_server() {
  rcon stop >/dev/null 2>&1 || true
  local i
  for i in $(seq 1 120); do
    [[ "$(docker inspect -f '{{.State.Running}}' ${BENCH_TAG}-server 2>/dev/null)" == true ]] || break
    sleep 1
  done
  docker kill ${BENCH_TAG}-server >/dev/null 2>&1 || true
  docker logs ${BENCH_TAG}-server > "$RUN_DIR/server/console-$1.log" 2>&1 || true
}

online_count() {
  rcon list 2>/dev/null | sed -n 's/.*There are \([0-9]*\).*/\1/p'
}

if [[ "$MODE" == startup ]]; then
  for i in $(seq 1 "$STARTS"); do
    tag="start$i"
    log "$RUN_ID $tag"
    start_server "$tag"
    sleep "${STARTUP_SETTLE_S:-20}"   # let async startup work finish
    rcon probe gc idle >/dev/null
    stop_server "$tag"
  done
  echo "{\"mode\":\"startup\",\"target\":\"$TARGET\",\"starts\":$STARTS}" > "$RUN_DIR/meta.json"
  log "$RUN_ID done"
  exit 0
fi

# ---- load run -------------------------------------------------------------
# (Host clock in ms via python: macOS date has no %N.)
SEED=$((1000 + REP))
log "$RUN_ID starting server"
start_server run
rx0=$(net_rx); tx0=$(net_tx)
echo -e "ingest_rx_start\t$rx0\ningest_tx_start\t$tx0" > "$RUN_DIR/net.tsv"

log "$RUN_ID bots joining ($PLAYERS)"
rcon probe phase ramp >/dev/null
docker run -d --name ${BENCH_TAG}-bots --network "$NET" --cpuset-cpus "$BOT_CPUS" \
  -e BOT_STATS_FILE=/out/bots.json -e BOT_JOIN_PER_SEC="${BOT_JOIN_PER_SEC:-4}" -v "$RUN_DIR/bots:/out" \
  analyse-${BENCH_TAG}-bots ${BENCH_TAG}-server 25565 "$PLAYERS" 7200 "$SEED" >/dev/null

need=$(( PLAYERS * 90 / 100 ))
ok=0
for _ in $(seq 1 300); do
  n=$(online_count || echo 0)
  if [[ -n "$n" && "$n" -ge "$need" ]]; then ok=1; break; fi
  sleep 2
done
if [[ $ok -ne 1 ]]; then
  echo "only ${n:-0}/$PLAYERS players online after ramp" >&2
  docker logs ${BENCH_TAG}-bots 2>&1 | tail -20 >&2
  exit 1
fi

log "$RUN_ID warmup ${WARMUP_S}s"
rcon probe phase warmup >/dev/null
sleep "$WARMUP_S"

log "$RUN_ID measuring ${MEASURE_S}s"
rx1=$(net_rx); tx1=$(net_tx)
python3 -I -c 'import time; print(int(time.time() * 1000))' > "$RUN_DIR/steady_start_ms"
rcon probe snapshot start >/dev/null
rcon probe phase steady >/dev/null
sleep "$MEASURE_S"
rcon probe phase post >/dev/null
rcon probe snapshot end >/dev/null
python3 -I -c 'import time; print(int(time.time() * 1000))' > "$RUN_DIR/steady_end_ms"
rx2=$(net_rx); tx2=$(net_tx)
echo -e "ingest_rx_steady_start\t$rx1\ningest_tx_steady_start\t$tx1\ningest_rx_steady_end\t$rx2\ningest_tx_steady_end\t$tx2" >> "$RUN_DIR/net.tsv"
echo -e "online_at_end\t$(online_count || echo 0)" >> "$RUN_DIR/net.tsv"

rcon probe gc loaded >/dev/null
log "$RUN_ID bots leaving"
docker stop -t 20 ${BENCH_TAG}-bots >/dev/null || true
docker logs ${BENCH_TAG}-bots > "$RUN_DIR/bots/console.log" 2>&1 || true
sleep "${POST_S:-15}"
stop_server run
echo -e "ingest_rx_end\t$(net_rx)\ningest_tx_end\t$(net_tx)" >> "$RUN_DIR/net.tsv"
cat > "$RUN_DIR/meta.json" <<EOF
{"mode":"load","target":"$TARGET","players":$PLAYERS,"rep":$REP,"seed":$SEED,
 "ingest_mode":"${INGEST_MODE:-ok}","warmup_s":$WARMUP_S,"measure_s":$MEASURE_S,"ingest_delay_ms":$INGEST_DELAY_MS,
 "server_cpus":"$SERVER_CPUS","server_heap":"$SERVER_HEAP"}
EOF
log "$RUN_ID done"
