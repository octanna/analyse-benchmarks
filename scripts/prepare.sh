#!/usr/bin/env bash
# One-time setup (needs internet): pinned downloads, local builds, Docker
# images, a self-signed cert for the mock ingest, and a server template.
#
# The template is a Paper server that has started once with no plugins:
# Paper has patched the vanilla jar and generated the flat world. Every
# benchmark run starts from a fresh copy of it, so all runs begin identical.
set -euo pipefail
source "$(dirname "$0")/lib.sh"

"$BENCH/scripts/fetch.sh"
"$BENCH/scripts/build.sh"

log "building bot and mock ingest images"
docker build --network host -q -t analyse-${BENCH_TAG}-bots "$BENCH/bots" >/dev/null
docker build --network host -q -t analyse-${BENCH_TAG}-ingest "$BENCH/mock-ingest" >/dev/null

CERTS="$CACHE/certs"
if [[ ! -f "$CERTS/truststore.jks" ]]; then
  log "creating self-signed cert for ingest.mock"
  mkdir -p "$CERTS"
  docker run --rm -v "$CERTS:/certs" "$JRE_IMAGE" bash -euc '
    cd /certs
    openssl req -x509 -newkey rsa:2048 -nodes -keyout ingest.key -out ingest.crt -days 3650 \
      -subj "/CN=ingest.mock" -addext "subjectAltName=DNS:ingest.mock" 2>/dev/null
    cp "$JAVA_HOME/lib/security/cacerts" truststore.jks
    keytool -importcert -noprompt -alias ingest-mock -file ingest.crt \
      -keystore truststore.jks -storepass changeit >/dev/null
    chmod 644 ingest.key
  '
fi

TEMPLATE="$CACHE/template"
if [[ ! -f "$TEMPLATE/.ready" ]]; then
  log "building server template (first Paper start, downloads the vanilla jar)"
  rm -rf "$TEMPLATE" && mkdir -p "$TEMPLATE"
  cp -R "$BENCH/configs/server/." "$TEMPLATE/"
  cp "$CACHE/downloads/paper-1.21.11-133.jar" "$TEMPLATE/paper.jar"
  docker run --rm -e SPAWN_RADIUS="${SPAWN_RADIUS:-400}" -v "$TEMPLATE:/data" -w /data "$JRE_IMAGE" bash -euc '
    mkfifo /tmp/console
    tail -f /tmp/console | java -Xms2G -Xmx2G -jar paper.jar --nogui > /tmp/server.out 2>&1 &
    for i in $(seq 1 600); do
      grep -q "Done (" /tmp/server.out 2>/dev/null && break
      sleep 1
    done
    grep "Done (" /tmp/server.out
    # Spread first spawns over a wide area, like players on a real map. With
    # everyone on one spot the server spends its time streaming each player
    # to every other player, which is a crowd test, not a plugin test.
    echo "gamerule respawn_radius ${SPAWN_RADIUS}" > /tmp/console
    # The vanilla Locator Bar (1.21.6+) compares every player with every other
    # player on each move and alone drops a 200 player server below 1 TPS.
    # Busy servers turn it off; it is off here for every run, baseline included.
    echo "gamerule locator_bar false" > /tmp/console
    # No mobs: bots do not fight, and natural spawning was the largest source
    # of run-to-run noise in the tick times.
    echo "gamerule spawn_mobs false" > /tmp/console
    sleep 2
    grep -iE "respawn_radius|locator_bar|spawn_mobs|Incorrect" /tmp/server.out || true
    echo stop > /tmp/console
    for i in $(seq 1 120); do pgrep -x java >/dev/null || break; sleep 1; done
    rm -rf logs crash-reports
  '
  # Keep plugins/.paper-remapped: it holds Paper's one-time server remap, so
  # runs do not pay ~10s of remapping that a real server only pays once.
  touch "$TEMPLATE/.ready"
fi

# Some plugins download drivers on first start (Plan fetches its SQLite JDBC
# driver). Benchmark runs are offline, so start each competitor once with
# internet and keep only the downloaded libraries, never its data or config.
LIBS="$CACHE/runtime-libs"
if [[ ! -f "$LIBS/.ready" ]]; then
  log "caching runtime libraries downloaded by competitor plugins"
  rm -rf "$LIBS" && mkdir -p "$LIBS"
  WARM="$(mktemp -d "${TMPDIR:-/tmp}/bench-warm.XXXXXX")"
  cp -R "$TEMPLATE/." "$WARM/"
  cp "$CACHE"/downloads/Plan-*.jar "$CACHE"/downloads/PlayerStats-*.jar "$CACHE"/downloads/PlayTime-*.jar "$WARM/plugins/"
  docker run --rm -v "$WARM:/data" -w /data "$JRE_IMAGE" bash -euc '
    mkfifo /tmp/console
    tail -f /tmp/console | java -Xms2G -Xmx2G -jar paper.jar --nogui > /tmp/server.out 2>&1 &
    for i in $(seq 1 600); do grep -q "Done (" /tmp/server.out 2>/dev/null && break; sleep 1; done
    sleep 30
    echo stop > /tmp/console
    for i in $(seq 1 120); do pgrep -x java >/dev/null || break; sleep 1; done
  '
  for dir in "$WARM"/plugins/*/libraries; do
    [[ -d "$dir" ]] || continue
    name="$(basename "$(dirname "$dir")")"
    mkdir -p "$LIBS/$name"
    cp -R "$dir" "$LIBS/$name/"
  done
  rm -rf "$WARM"
  touch "$LIBS/.ready"
fi
log "prepare done"
