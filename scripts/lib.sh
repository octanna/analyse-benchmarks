# Shared settings for the benchmark scripts. Sourced, not executed.
BENCH="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CACHE="$BENCH/.cache"
WORK="$BENCH/.work"
# Where runs go: $RUNS if set (run-matrix.sh sets .work/<profile>/runs), else .work/runs.

# Prefix for every container, volume, network and image this harness creates,
# so two copies of the harness on one machine never remove each other's
# containers. Two copies must still never run at the same time: they share CPUs.
BENCH_TAG="${BENCH_TAG:-pubbench}"

# Pinned images (digests also recorded in versions.lock.json).
# Java 25: Plan 5.9 build 3983 ships classes compiled for Java 25.
JRE_IMAGE="eclipse-temurin:25-jre@sha256:daac5882d913911e9e6a8636545b89fa774963a97a2f18f57825d288246ff15a"
MAVEN_IMAGE="maven:3.9-eclipse-temurin-21@sha256:99e61abcff91a9b1333463bd8451fb18495d6eba9250ac66a338b518f8278320"
NODE_IMAGE="node:22-bookworm-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e"
PYTHON_IMAGE="python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14"

# Isolated network with no route out, so nothing can reach a real API.
NET="${BENCH_TAG}-net"

# CPU pinning inside the Docker VM, so bots never share the server's cores.
SERVER_CPUS="${SERVER_CPUS:-0-3}"
BOT_CPUS="${BOT_CPUS:-4-9}"
AUX_CPUS="${AUX_CPUS:-10}"

SERVER_MEM="${SERVER_MEM:-4g}"
SERVER_HEAP="${SERVER_HEAP:-3G}"
RCON_PASSWORD="bench"

ensure_network() {
  docker network inspect "$NET" >/dev/null 2>&1 || docker network create --internal "$NET" >/dev/null
}

# Run an RCON command against the server from the control container.
rcon() { docker exec ${BENCH_TAG}-ingest python /app/rcon.py ${BENCH_TAG}-server 25575 "$RCON_PASSWORD" "$*"; }

# File name of a pinned plugin in versions.lock.json.
lock_file() { python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["plugins"][sys.argv[2]]["file"])' "$BENCH/versions.lock.json" "$1"; }

# Path of the jar for a target. Empty for the no-plugin baseline. Any name not
# in versions.lock.json is looked up as .cache/plugins/<name>.jar, so you can
# drop in a jar of your own and pass its name as a target.
target_jar() {
  local file
  [[ "$1" == baseline ]] && return 0
  if file="$(lock_file "$1" 2>/dev/null)"; then echo "$CACHE/downloads/$file"; return 0; fi
  if [[ -f "$CACHE/plugins/$1.jar" ]]; then echo "$CACHE/plugins/$1.jar"; return 0; fi
  return 1
}

# Refuse to start while containers that are not ours are running: another
# benchmark (or anything else busy) would skew the numbers, and ours would
# skew theirs. Set ALLOW_BUSY_DOCKER=1 to override.
require_idle_docker() {
  [[ "${ALLOW_BUSY_DOCKER:-0}" == 1 ]] && return 0
  local others
  others="$(docker ps --format '{{.Names}}' | grep -v "^${BENCH_TAG}-" || true)"
  if [[ -n "$others" ]]; then
    echo "ABORT: other containers are running, so this machine is busy: $(echo $others)" >&2
    return 4
  fi
}

log() { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*" >&2; }
